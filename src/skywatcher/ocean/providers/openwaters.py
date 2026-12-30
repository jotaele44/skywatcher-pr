"""Open Waters AIS (https://openwaters.io/ais/), a volunteer-run aggregator.

An area query answers with *last known* positions: vessels heard in the last 30
minutes, plus stationary ones last heard up to 7 days ago. It is not a list of
vessels moving now, and ``observed_at`` says how old each position is.

The upstream ``bbox`` is ``minLat,minLon,maxLat,maxLon``, latitude first, unlike
the rest of this repository. The wrong order is not an error upstream: it returns
an empty collection with HTTP 200.

Nothing is stored. Each AIS source behind Open Waters sets its own terms; the
credit lines the response carries are passed on and must be displayed.
"""

from __future__ import annotations

import gzip
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from .. import config
from ..models import InvalidPosition, normalize_mmsi, normalize_time, number, vessel_record
from .base import OceanProvider, OceanProviderError, RateLimited, VesselNotFound

SOURCE_ID = "openwaters"
SOURCE_TIER = "T2"
DEFAULT_ATTRIBUTION = "Open Waters AIS (https://openwaters.io/ais/)"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
FAILURE_TTL_S = 15.0
MAX_BACKOFF_S = 900.0
CACHE_ENTRIES = 64

Opener = Callable[[urllib.request.Request, float], tuple[Mapping[str, str], bytes]]


def _default_opener(request: urllib.request.Request, timeout: float) -> tuple[Mapping[str, str], bytes]:
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - base URL is checked below
        headers = {key.lower(): value for key, value in response.headers.items()}
        return headers, response.read(MAX_RESPONSE_BYTES + 1)


def upstream_bbox(bbox: Sequence[float]) -> str:
    """``west,south,east,north`` to the upstream ``minLat,minLon,maxLat,maxLon``."""

    west, south, east, north = bbox
    return ",".join(f"{value:g}" for value in (south, west, north, east))


def _attribution(payload: Mapping[str, Any]) -> list[str]:
    found = payload.get("attribution")
    lines = [str(line) for line in found.values() if line] if isinstance(found, Mapping) else []
    return list(dict.fromkeys(lines)) or [DEFAULT_ATTRIBUTION]


def _vessel(feature: Mapping[str, Any]) -> dict[str, Any]:
    properties = feature.get("properties")
    geometry = feature.get("geometry")
    if not isinstance(properties, Mapping) or not isinstance(geometry, Mapping):
        raise InvalidPosition("not a point feature")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise InvalidPosition("not a point feature")
    return vessel_record(
        {
            "mmsi": properties.get("mmsi"),
            "observed_at": properties.get("position_at"),
            "lat": coordinates[1],
            "lon": coordinates[0],
            "sog_kn": properties.get("sog"),
            "cog_deg": properties.get("cog"),
            "heading_deg": properties.get("heading"),
            "nav_status": properties.get("nav_status"),
            "vessel_name": properties.get("name"),
            "call_sign": properties.get("callsign"),
            "imo": properties.get("imo"),
            "ship_type": properties.get("type"),
            "flag": properties.get("flag"),
            "destination": properties.get("destination"),
            "length_m": properties.get("length"),
            "beam_m": properties.get("beam"),
            "draught_m": properties.get("draught"),
            # "udp:<station id>": keep the feed, drop the volunteer's station id.
            "source_feed": str(properties.get("source") or "").split(":", 1)[0],
        },
        source=SOURCE_ID,
        source_tier=SOURCE_TIER,
        mode="last_known",
    )


def parse_vessels(payload: Any) -> dict[str, Any]:
    features = payload.get("features") if isinstance(payload, Mapping) else None
    if not isinstance(features, list):
        raise OceanProviderError("Open Waters did not return a feature collection")
    vessels: dict[str, dict[str, Any]] = {}
    rejected = 0
    for feature in features:
        try:
            record = _vessel(feature if isinstance(feature, Mapping) else {})
        except InvalidPosition:
            rejected += 1
            continue
        known = vessels.get(record["mmsi"])
        if known is None or record["observed_at"] > known["observed_at"]:
            vessels[record["mmsi"]] = record
    return {
        "vessels": list(vessels.values()),
        "attribution": _attribution(payload),
        "truncated": bool(payload.get("truncated")),
        "rejected": rejected,
    }


def parse_track(payload: Any, mmsi: str) -> dict[str, Any]:
    properties = payload.get("properties") if isinstance(payload, Mapping) else None
    if not isinstance(properties, Mapping):
        raise OceanProviderError("Open Waters did not return a track")
    geometry = payload.get("geometry") or {}
    coordinates = geometry.get("coordinates") or []
    if geometry.get("type") == "Point":
        coordinates = [coordinates]
    times = properties.get("times") or []
    if len(times) != len(coordinates):
        raise OceanProviderError("Open Waters track times do not match its positions")

    def aligned(name: str) -> list[Any]:
        values = properties.get(name) or []
        return values if len(values) == len(coordinates) else [None] * len(coordinates)

    breaks = set(properties.get("breaks") or [])
    points: list[dict[str, Any]] = []
    new_leg = True
    for index, (position, when, sog, cog) in enumerate(zip(coordinates, times, aligned("sog"), aligned("cog"), strict=True)):
        new_leg = new_leg or index in breaks
        lat, lon = (position[1], position[0]) if len(position) >= 2 else (None, None)
        if number(lat, -90, 90.000001) is None or number(lon, -180, 180.000001) is None:
            continue
        try:
            observed_at = normalize_time(when)
        except InvalidPosition as exc:
            raise OceanProviderError("Open Waters track has an unreadable time") from exc
        points.append(
            {
                "observed_at": observed_at,
                "lat": lat,
                "lon": lon,
                "sog_kn": number(sog, 0, 102.3),
                "cog_deg": number(cog, 0, 360),
                "new_leg": new_leg,
            }
        )
        new_leg = False
    return {"mmsi": mmsi, "points": points, "attribution": _attribution(payload)}


class _Lane:
    """One kind of upstream request: its cache, its budget and its back-off."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.lock = threading.Lock()
        self.sent: deque[float] = deque()
        self.blocked_until = 0.0
        self.cache: OrderedDict[str, tuple[float, dict[str, Any] | OceanProviderError]] = OrderedDict()


class OpenWatersProvider(OceanProvider):
    name = "Open Waters"

    def __init__(
        self,
        *,
        api_base: str | None = None,
        token: str | None = None,
        opener: Opener | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.api_base = (api_base or config.OPENWATERS_API_BASE).rstrip("/")
        if not self.api_base.startswith("https://"):
            raise OceanProviderError("the Open Waters base URL must use https")
        self._token = config.OPENWATERS_TOKEN if token is None else token
        self._open = opener or _default_opener
        self._clock = clock
        self._areas = _Lane(config.AREA_QUERIES_PER_MIN)
        self._tracks = _Lane(config.TRACK_REQUESTS_PER_MIN)

    def fetch_vessels(self, bbox: Sequence[float]) -> dict[str, Any]:
        query = urllib.parse.urlencode({"bbox": upstream_bbox(bbox), "kind": "vessel"}, safe=",")
        path = f"/v1/vessels?{query}"
        return self._cached(self._areas, path, lambda: parse_vessels(self._get(self._areas, path)))

    def fetch_track(self, mmsi: str, hours: int) -> dict[str, Any]:
        mmsi = normalize_mmsi(mmsi)
        since = datetime.fromtimestamp(self._clock(), timezone.utc) - timedelta(hours=hours)
        query = urllib.parse.urlencode({"from": since.isoformat(timespec="seconds").replace("+00:00", "Z")}, safe=":")
        path = f"/v1/vessels/{mmsi}/track"
        return self._cached(
            self._tracks, f"{mmsi}/{hours}", lambda: parse_track(self._get(self._tracks, f"{path}?{query}"), mmsi)
        )

    def _cached(self, lane: _Lane, key: str, load: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        # Held during the request, so tabs that ask together share one answer.
        with lane.lock:
            hit = lane.cache.get(key)
            if hit is None or hit[0] <= self._clock():
                outcome: dict[str, Any] | OceanProviderError
                try:
                    outcome, ttl = load(), config.CACHE_TTL_S
                except OceanProviderError as exc:
                    outcome, ttl = exc, FAILURE_TTL_S
                hit = (self._clock() + ttl, outcome)
                lane.cache[key] = hit
                lane.cache.move_to_end(key)
                while len(lane.cache) > CACHE_ENTRIES:
                    lane.cache.popitem(last=False)
        if isinstance(hit[1], OceanProviderError):
            raise type(hit[1])(str(hit[1]))
        return hit[1]

    def _get(self, lane: _Lane, path: str) -> Any:
        now = self._clock()
        while lane.sent and lane.sent[0] <= now - 60:
            lane.sent.popleft()
        if now < lane.blocked_until or len(lane.sent) >= lane.per_minute:
            raise RateLimited("Open Waters request budget is spent for this minute")
        lane.sent.append(now)

        request = urllib.request.Request(
            f"{self.api_base}{path}",
            headers={
                "User-Agent": config.OPENWATERS_USER_AGENT,
                "Accept": "application/geo+json, application/json",
                "Accept-Encoding": "gzip",
            },
        )
        if self._token:
            # Unredirected: a redirect must not carry the token to another host.
            request.add_unredirected_header("Authorization", f"Bearer {self._token}")
        try:
            headers, body = self._open(request, config.FETCH_TIMEOUT_S)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise VesselNotFound("Open Waters does not know this vessel") from exc
            if exc.code == 429:
                lane.blocked_until = now + _retry_after(exc.headers)
                raise RateLimited("Open Waters answered 429") from exc
            raise OceanProviderError(f"Open Waters answered HTTP {exc.code}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise OceanProviderError(f"Open Waters could not be reached: {exc}") from exc
        return _decode(headers, body)


def _retry_after(headers: Any) -> float:
    try:
        seconds = float(headers.get("Retry-After"))
    except (AttributeError, TypeError, ValueError):
        return 60.0
    return min(MAX_BACKOFF_S, max(1.0, seconds))


def _decode(headers: Mapping[str, str], body: bytes) -> Any:
    if len(body) > MAX_RESPONSE_BYTES:
        raise OceanProviderError("Open Waters response is too large")
    try:
        if headers.get("content-encoding", "").lower() == "gzip":
            body = gzip.decompress(body)
        return json.loads(body)
    except (OSError, EOFError, ValueError) as exc:
        raise OceanProviderError("Open Waters returned an unreadable response") from exc
