"""Live public-feed endpoints for the /live airspace map.

Live aircraft come from one shared collector (``adsb/collector.py``) that fuses
adsb.fi, OpenSky and adsb.lol, so several map tabs cost no extra upstream
requests. Traces come from adsb.lol, playback from the recorder's own database and,
where nothing was recorded, from adsb.lol; routes come from adsbdb and then
adsb.lol, tiles from the key-gated openAIP. The browser cannot call these
services directly: they send no CORS headers or share one per-address allowance,
the replay chunks are ~15 MB each and are cut down here to the viewport, and the
openAIP key must not ship in the frontend bundle.

Upstream failures are reported in-band (``status`` plus ``reason``) with HTTP
200, because the backend itself is healthy; the GUI renders them as offline or
stale states. Malformed requests are HTTP 422. Nothing is stored unless the
recorder is running; ``POST /recorder/start`` and ``/stop`` are the only writes
and need the backend's write guard.
"""

from __future__ import annotations

import logging
import os
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response

from adsb import config as adsb_config
from adsb import recording
from adsb.collector import Collector, RecorderError
from adsb.heatmap import HeatmapFormatError, chunk_index, decode_heatmap
from adsb.providers import get_provider
from adsb.providers.adsblol import (
    ATTRIBUTION,
    LICENSE,
    AdsbLolProvider,
    UpstreamNotFound,
    normalize_hex,
)
from adsb.providers.base import ProviderError

from .query import QueryValidationError, parse_bbox
from .time import UTCValidationError, parse_utc_datetime

router = APIRouter(prefix="/api/console/live", tags=["console-live"])
logger = logging.getLogger(__name__)

# Clients get fixed, user-safe reasons; the exception detail (upstream URLs,
# network errors) is logged server-side only.
UPSTREAM_REASON = "adsb.lol could not be reached or returned an error; details are in the backend log."
NOT_FOUND_REASONS = {
    "adsblol.trace": "adsb.lol has no trace for this aircraft on this day.",
    "adsblol.replay": "adsb.lol has no replay data for this time.",
    "live.routes": "No route data was returned.",
}
LIVE_REASON = "No live aircraft feed could be reached; see Sources. Details are in the backend log."
ROUTES_REASON = "The route services could not be reached; details are in the backend log."
# One adsbdb request per callsign, so only this many per call; the rest go to
# adsb.lol, which takes up to 100 in one request.
MAX_ADSBDB_ROUTES = 10
DECODE_REASON = "The adsb.lol replay chunk could not be decoded."

OPENAIP_TILE_URL = os.getenv(
    "OPENAIP_TILE_URL", "https://api.tiles.openaip.net/api/data/openaip/{z}/{x}/{y}.png"
)
REPLAY_FIELDS = ["hex", "lat", "lon", "alt_baro", "gs", "source_type", "flight", "squawk"]
_COLLECTOR: Collector | None = None
_COLLECTOR_GUARD = threading.Lock()
_recorder_db: Callable[[], Path] | None = None


def bind_recorder_db(path: Callable[[], Path]) -> None:
    """Where the recorder writes; ``server/backend/main.py`` supplies its ADS-B database."""

    global _recorder_db
    _recorder_db = path


def get_live_provider() -> AdsbLolProvider:
    # The registry's instance: it shares one daily allowance with the collector.
    provider = get_provider("adsblol")
    assert isinstance(provider, AdsbLolProvider)
    return provider


def get_live_collector() -> Collector:
    global _COLLECTOR
    with _COLLECTOR_GUARD:
        if _COLLECTOR is None:
            _COLLECTOR = Collector(db_path=_recorder_db)
        return _COLLECTOR


def start_recorder_if_configured() -> None:
    """Called once when the backend starts (see ``adsb.config.recorder_autostart``)."""

    if not adsb_config.recorder_autostart():
        return
    try:
        get_live_collector().start_recording()
    except RecorderError as exc:
        logger.warning("ADS-B recorder not started: %s", exc)


def shutdown_collector() -> None:
    global _COLLECTOR
    with _COLLECTOR_GUARD:
        collector, _COLLECTOR = _COLLECTOR, None
    if collector is not None:
        collector.shutdown()


def require_recorder_access() -> None:
    """Placeholder for the write guard; fails closed until main.py binds it."""

    raise HTTPException(status_code=503, detail="Recorder access is not configured")


LiveProvider = Annotated[AdsbLolProvider, Depends(get_live_provider)]
LiveCollector = Annotated[Collector, Depends(get_live_collector)]


def _openaip_key() -> str:
    return os.getenv("OPENAIP_API_KEY", "").strip()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _source(feed: str, url: str | None = None) -> dict[str, Any]:
    return {
        "provider": "adsb.lol",
        "feed": feed,
        "upstream_url": url,
        "license": LICENSE,
        "attribution": ATTRIBUTION,
        "source_family": "operational_position",
        "source_method": "public_aggregator_api",
        "persisted": False,
    }


def _fused_source(feed: str, used: list[dict[str, Any]], recording: bool) -> dict[str, Any]:
    """Provenance of a fused answer: every feed that contributed, with its terms."""

    return {
        "provider": ", ".join(item["label"] for item in used),
        "feed": feed,
        "feeds": [{key: item[key] for key in ("id", "label", "url", "license", "attribution")} for item in used],
        "license": "; ".join(dict.fromkeys(item["license"] for item in used)),
        "attribution": ", ".join(item["attribution"] for item in used),
        "redistributable": bool(used) and all(item["redistributable"] for item in used),
        "source_family": "operational_position",
        "source_method": "public_aggregator_api",
        "persisted": recording,
    }


def _log_safe(value: object) -> str:
    """Single-line text for logs, so upstream or request text cannot forge log lines."""

    return str(value).replace("\r", " ").replace("\n", " ")


def _unavailable(feed: str, exc: Exception, **extra: Any) -> dict[str, Any]:
    logger.warning("live feed %s unavailable: %s", feed, _log_safe(exc))
    if isinstance(exc, UpstreamNotFound):
        reason = NOT_FOUND_REASONS.get(feed, UPSTREAM_REASON)
    elif isinstance(exc, HeatmapFormatError):
        reason = DECODE_REASON
    else:
        reason = {"live.routes": ROUTES_REASON}.get(feed, UPSTREAM_REASON)
    return {
        "feed": feed,
        "status": "upstream_unavailable",
        "reason": reason,
        "fetched_at_utc": _now_iso(),
        "source": _source(feed),
        **extra,
    }


def _bbox(value: str) -> list[float]:
    try:
        parsed = parse_bbox(value)
    except QueryValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if parsed is None:
        raise HTTPException(status_code=422, detail="bbox is required (west,south,east,north)")
    return list(parsed)


@router.get("/status")
def live_status() -> dict[str, Any]:
    """Configuration-only status of every backend-mediated live feed."""

    openaip_ready = bool(_openaip_key())
    return {
        "generated_at_utc": _now_iso(),
        "network_required": True,
        "feeds": [
            {"id": "live.aircraft", "label": "Live aircraft (adsb.fi, OpenSky, adsb.lol)", "status": "configured", "endpoint": "/api/console/live/aircraft"},
            {"id": "live.military", "label": "Military aircraft (same feeds, military flag)", "status": "configured", "endpoint": "/api/console/live/aircraft?military=true"},
            {"id": "adsblol.trace", "label": "Aircraft traces (adsb.lol traces / globe_history)", "status": "configured", "endpoint": "/api/console/live/trace/{hex}"},
            {"id": "adsblol.replay", "label": "Replay (adsb.lol globe_history heatmap chunks)", "status": "configured", "endpoint": "/api/console/live/replay"},
            {"id": "live.routes", "label": "Flight routes (adsbdb, then adsb.lol)", "status": "configured", "endpoint": "/api/console/live/routes"},
            {
                "id": "openaip.tiles",
                "label": "openAIP aeronautical tiles",
                "status": "configured" if openaip_ready else "missing_credentials",
                "reason": None if openaip_ready else "Set OPENAIP_API_KEY (free key from openaip.net) on the backend.",
                "endpoint": "/api/console/live/tiles/openaip/{z}/{x}/{y}.png",
            },
        ],
        "adsblol": {
            "api_base": adsb_config.ADSBLOL_API_BASE,
            "site_base": adsb_config.ADSBLOL_SITE_BASE,
            "max_radius_nm": adsb_config.ADSBLOL_MAX_RADIUS_NM,
            "license": LICENSE,
            "attribution": ATTRIBUTION,
        },
        "openaip": {"configured": openaip_ready},
        "policy": {
            "persisted": "only while the recorder runs; see /api/console/live/sources",
            "bot_protected_endpoints_used": False,
            "fr24_scraping": False,
            "upstream_errors_in_band": True,
        },
    }


@router.get("/aircraft")
def live_aircraft(
    collector: LiveCollector,
    bbox: str = Query(..., description="west,south,east,north"),
    military: bool = Query(False, description="Only aircraft flagged military by the feeds"),
    hex: str | None = Query(None, description="Comma-separated ICAO addresses to include even outside the view"),
) -> dict[str, Any]:
    box = _bbox(bbox)
    hexes = [part for part in (hex or "").split(",") if part.strip()]
    feed = "live.military" if military else "live.aircraft"
    try:
        hexes = [normalize_hex(part) for part in hexes]
    except ProviderError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        result = collector.live_aircraft(box, military=military, hexes=hexes)
    except ProviderError as exc:
        logger.warning("live feed %s unavailable: %s", feed, _log_safe(exc))
        return {
            "feed": feed,
            "status": "upstream_unavailable",
            "reason": LIVE_REASON,
            "fetched_at_utc": _now_iso(),
            "source": _fused_source(feed, [], False),
            "aircraft": [],
            "bbox": box,
        }
    used = [item for item in collector.feed_status() if item["id"] in result["feeds"]]
    return {
        "feed": feed,
        "status": "available",
        "reason": None if result["coverage"].get("complete", True) else (
            "View is wider than the 250 NM upstream query radius; aircraft near the edges may be missing."
        ),
        "fetched_at_utc": _now_iso(),
        "upstream_now_ms": result.get("now"),
        "bbox": box,
        "coverage": result["coverage"],
        "count": len(result["aircraft"]),
        "aircraft": result["aircraft"],
        "source": _fused_source(feed, used, bool(collector.recorder_status()["recording"])),
    }


@router.get("/sources")
def live_sources(collector: LiveCollector) -> dict[str, Any]:
    """Every feed's health, remaining allowance and contribution, plus the recorder."""

    recorder = collector.recorder_status()
    return {
        "generated_at_utc": _now_iso(),
        "area": {"lat": collector.lat, "lon": collector.lon, "radius_nm": collector.radius_nm},
        "sources": [
            {
                **{key: value for key, value in row.items() if key not in ("last_success", "retry_at", "allowance")},
                "last_success_utc": _iso(row["last_success"]),
                "retry_at_utc": _iso(row["retry_at"]),
                "allowance": {
                    "limit": row["allowance"]["limit"],
                    "remaining": row["allowance"]["remaining"],
                    "resets_at_utc": _iso(row["allowance"]["resets_at"]),
                },
            }
            for row in collector.feed_status()
        ],
        "recorder": {
            **{key: value for key, value in recorder.items() if key != "since"},
            "since_utc": _iso(recorder["since"]),
        },
        "note": "Volunteer receivers cannot see everything. An aircraft missing here was not received; it may still be there.",
    }


@router.post("/recorder/start", dependencies=[Depends(require_recorder_access)])
def start_recorder(collector: LiveCollector) -> dict[str, Any]:
    try:
        collector.start_recording()
    except RecorderError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return live_sources(collector)


@router.post("/recorder/stop", dependencies=[Depends(require_recorder_access)])
def stop_recorder(collector: LiveCollector) -> dict[str, Any]:
    collector.stop_recording()
    return live_sources(collector)


@router.get("/trace/{hex_id}")
def live_trace(
    provider: LiveProvider,
    hex_id: str,
    day: str | None = Query(None, alias="date", description="UTC day YYYY-MM-DD; omit for today"),
) -> dict[str, Any]:
    try:
        hex_id = normalize_hex(hex_id)
        parsed_day = date.fromisoformat(day) if day else None
    except (ProviderError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        trace = provider.fetch_trace(hex_id, parsed_day)
    except ProviderError as exc:
        return _unavailable("adsblol.trace", exc, hex=hex_id, points=[])
    return {
        "feed": "adsblol.trace",
        "status": "available" if trace["points"] else "empty",
        "reason": None if trace["points"] else "Upstream trace file has no positions for this aircraft and day.",
        "fetched_at_utc": _now_iso(),
        **{key: value for key, value in trace.items() if key != "upstream_url"},
        "source": _source("adsblol.trace", trace.get("upstream_url")),
    }


def _recording_path() -> Path | None:
    return _recorder_db() if _recorder_db is not None else None


@router.get("/recording/activity")
def live_recording_activity(
    start: str = Query(..., description="ISO-8601 UTC start, usually local midnight"),
    hours: int = Query(24, ge=1, le=48),
) -> dict[str, Any]:
    """How much was recorded per quarter hour, and when nothing was being recorded."""

    try:
        begin = parse_utc_datetime(start, field_name="start")
    except UTCValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    path = _recording_path()
    base = {"feed": "recording.activity", "start_utc": _iso(begin.timestamp()), "hours": hours}
    try:
        answer = (
            recording.activity(path, begin.timestamp(), begin.timestamp() + hours * 3600)
            if path is not None
            else {"bucket_s": recording.BUCKET_S, "buckets": [], "stretches": []}
        )
    except recording.RecordingUnavailable as exc:
        logger.warning("recording activity unavailable: %s", _log_safe(exc.__cause__))
        return {**base, "status": "unavailable", "reason": recording.UNREADABLE, "buckets": [], "stretches": []}
    return {**base, "status": "available", "reason": None, **answer}


def _recorded_replay(moment: datetime, box: list[float], window_s: int) -> tuple[dict[str, Any] | None, float | None]:
    """The recorded answer for ``moment``, or when the next recording starts."""

    path = _recording_path()
    if path is None:
        return None, None
    ts = moment.timestamp()
    ahead = [item for item in recording.stretches(path, ts, ts + 86_400) if item[1] - ts > recording.FRAME_S]
    if not ahead or ahead[0][0] > ts:
        return None, float(ahead[0][0]) if ahead else None
    end = min(ts + window_s, float(ahead[0][1]))
    answer = recording.frames(path, box, ts, end)
    return {
        "feed": "recording.replay",
        "status": "available",
        "reason": None,
        "ts_utc": _iso(ts),
        "clamped_to_latest": False,
        "fields": recording.FIELDS,
        "window": {"start_utc": _iso(ts), "end_utc": _iso(end)},
        "thinning": {"positions": answer["positions"], "one_in": answer["one_in"]},
        "valid_s": answer["valid_s"],
        "frames": answer["frames"],
        "source": {
            "provider": "Your recording",
            "feed": "recording.replay",
            "feeds": answer["feeds"],
            "license": "; ".join(answer["licenses"]),
            "source_family": "operational_position",
            "source_method": "local_recording",
            "persisted": True,
        },
    }, None


@router.get("/replay")
def live_replay(
    provider: LiveProvider,
    ts: str = Query(..., description="ISO-8601 UTC timestamp to replay from"),
    bbox: str = Query(..., description="west,south,east,north"),
    window_s: int = Query(300, ge=10, le=1800, description="Seconds of frames to return from ts"),
) -> dict[str, Any]:
    """Past aircraft: this computer's own recording where there is one, else adsb.lol."""

    box = _bbox(bbox)
    try:
        requested = parse_utc_datetime(ts, field_name="ts")
    except UTCValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    common = {
        "requested_ts_utc": requested.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "bbox": box,
        "recording_error": None,
    }
    recorded_from: float | None = None
    try:
        recorded, recorded_from = _recorded_replay(requested, box, window_s)
        if recorded is not None:
            return {**common, **recorded, "fetched_at_utc": _now_iso()}
    except recording.RecordingUnavailable as exc:
        logger.warning("recorded playback unavailable: %s", _log_safe(exc.__cause__))
        common["recording_error"] = recording.UNREADABLE
    latest_start = provider.latest_complete_chunk_start()
    latest_end = latest_start + timedelta(minutes=30)
    moment = requested
    clamped = False
    if requested >= latest_end:
        # Same rule as the adsb.lol map: the half hour in progress is not yet
        # published, so jump to one minute into the newest complete chunk.
        moment = latest_start + timedelta(minutes=1)
        clamped = True
    chunk_start = moment.replace(minute=(moment.minute // 30) * 30, second=0, microsecond=0)
    window_end = min(moment.timestamp() + window_s, (chunk_start + timedelta(minutes=30)).timestamp())
    if recorded_from is not None and recorded_from > moment.timestamp():
        window_end = min(window_end, recorded_from)  # the recording takes over from there
    base = {
        **common,
        "ts_utc": moment.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "clamped_to_latest": clamped,
        "latest_available_utc": _iso(latest_end.timestamp() - 1),
        "fields": REPLAY_FIELDS,
    }
    try:
        path, data = provider.fetch_heatmap_chunk(moment)
        # Start at the slice covering ``moment`` (slices are ~10 s apart).
        chunk = decode_heatmap(data, bbox=tuple(box), start=moment.timestamp() - 15, end=window_end)
    except (ProviderError, HeatmapFormatError) as exc:
        return _unavailable("adsblol.replay", exc, frames=[], **base)
    frames = []
    for item in chunk.slices:
        rows = []
        for pos in item.positions:
            ident = chunk.identities.get(pos.hex, {})
            rows.append([pos.hex, pos.lat, pos.lon, pos.alt_baro, pos.gs, pos.source_type, ident.get("flight"), ident.get("squawk")])
        frames.append({"t": round(item.timestamp, 3), "interval_s": item.interval_s, "aircraft": rows})
    while len(frames) > 1 and frames[1]["t"] <= moment.timestamp():
        frames.pop(0)
    return {
        "feed": "adsblol.replay",
        **base,
        "status": "available" if frames else "empty",
        "reason": None if frames else "No replay slices exist for this time window.",
        "fetched_at_utc": _now_iso(),
        "chunk": {
            "path": path,
            "index": chunk_index(moment),
            "start_utc": _iso(chunk_start.timestamp()),
            "end_utc": _iso((chunk_start + timedelta(minutes=30)).timestamp()),
        },
        "window": {"start_utc": _iso(frames[0]["t"]) if frames else None, "end_utc": _iso(window_end)},
        "frames": frames,
        "source": _source("adsblol.replay", f"{provider.site_base}/{path}"),
    }


def _routes_source(services: list[str]) -> dict[str, Any]:
    return {
        "provider": ", ".join(services),
        "feed": "live.routes",
        "source_family": "schedule_lookup",
        "source_method": "public_aggregator_api",
        "caution": "A scheduled route for the callsign, not proof of where this flight is going.",
        "persisted": False,
    }


@router.post("/routes")
def live_routes(
    payload: Annotated[dict[str, Any], Body(description='{"planes": [{"callsign", "lat", "lng"}]}')],
    provider: LiveProvider,
    collector: LiveCollector,
) -> dict[str, Any]:
    planes = payload.get("planes")
    if not isinstance(planes, list) or not all(isinstance(plane, dict) for plane in planes):
        raise HTTPException(status_code=422, detail="planes must be a list of objects")
    try:
        cleaned = [
            {
                "callsign": str(plane.get("callsign") or "").strip().upper(),
                "lat": float(plane.get("lat") or 0),
                "lng": float(plane.get("lng") or 0),
            }
            for plane in planes[:100]
        ]
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="planes need a callsign and numeric lat/lng") from exc
    found: dict[str, dict[str, Any]] = {}
    failure: ProviderError | None = None
    for plane in cleaned[:MAX_ADSBDB_ROUTES]:
        try:
            route = collector.lookups.route(plane["callsign"], plane["lat"], plane["lng"])
        except ProviderError as exc:
            failure = exc
            break  # the service is down; do not wait for it once per callsign
        if route:
            found[plane["callsign"]] = route
    # adsb.lol fills the unknown ones, and those whose schedule the aircraft is nowhere near.
    rest = [plane for plane in cleaned if found.get(plane["callsign"], {}).get("plausible", False) is False]
    if rest:
        try:
            for route in provider.fetch_routes(rest):
                known = found.get(route["callsign"])
                if known is None or route.get("plausible"):
                    found[route["callsign"]] = {**route, "source": "adsb.lol"}
            failure = None
        except ProviderError as exc:
            failure = exc
    if failure is not None and not found:
        return {**_unavailable("live.routes", failure, routes=[]), "source": _routes_source([])}
    return {
        "feed": "live.routes",
        "status": "available",
        "reason": None,
        "fetched_at_utc": _now_iso(),
        "routes": list(found.values()),
        "source": _routes_source(sorted({route["source"] for route in found.values()})),
    }


def _fetch_openaip_tile(url: str, key: str) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": adsb_config.ADSBLOL_USER_AGENT, "x-openaip-api-key": key},
    )
    with urllib.request.urlopen(request, timeout=adsb_config.FETCH_TIMEOUT_S) as response:  # noqa: S310 - fixed https base
        return response.read()


def _tile_part(value: int) -> str:
    """Digits-only text for one tile coordinate.

    FastAPI already rejects non-integers and the caller range-checks them; this
    keeps the upstream URL path to plain digits even if those checks change.
    """

    text = str(value)
    if text.isdigit():
        return text
    raise HTTPException(status_code=422, detail="tile coordinates must be non-negative integers")


@router.get("/tiles/openaip/{z}/{x}/{y}.png")
def openaip_tile(z: int, x: int, y: int) -> Response:
    if not 0 <= z <= 14 or not (0 <= x < 2**z and 0 <= y < 2**z):
        raise HTTPException(status_code=422, detail="tile coordinates are out of range")
    key = _openaip_key()
    if not key:
        raise HTTPException(status_code=503, detail="OPENAIP_API_KEY is not configured on the backend")
    url = OPENAIP_TILE_URL.format(z=_tile_part(z), x=_tile_part(x), y=_tile_part(y))
    try:
        body = _fetch_openaip_tile(url, key)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return Response(status_code=204)
        logger.warning("openAIP tile request failed: HTTP %s", exc.code)
        raise HTTPException(status_code=502, detail="openAIP tile request failed") from exc
    except (urllib.error.URLError, OSError) as exc:
        logger.warning("openAIP tile request failed: %s", _log_safe(exc))
        raise HTTPException(status_code=502, detail="openAIP tile request failed") from exc
    return Response(content=body, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})
