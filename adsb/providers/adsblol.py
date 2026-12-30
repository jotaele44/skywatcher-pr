"""
adsb.lol provider — keyless community ADS-B aggregator (data: ODbL-1.0).

Covers every aircraft data source the adsb.lol web map uses, through public
endpoints only:

* live positions — ``api.adsb.lol/v2/point/{lat}/{lon}/{radius_nm}``
  (documented public API; the radius is capped at 250 NM upstream);
* military-only view — ``api.adsb.lol/v2/mil``;
* selected aircraft outside the view — ``api.adsb.lol/v2/hex/{hex}``;
* per-aircraft tracks — ``adsb.lol/data/traces/..`` (today) and
  ``adsb.lol/globe_history/YYYY/MM/DD/traces/..`` (past days);
* replay — ``adsb.lol/globe_history/YYYY/MM/DD/heatmap/NN.bin.ttf``
  half-hour chunks, decoded by :mod:`adsb.heatmap`;
* flight routes — ``api.adsb.lol/api/0/routeset``.

The web map's internal ``re-api`` endpoint is protected by a bot-verification
challenge and is intentionally not used. Transport is stdlib ``urllib`` so the
core stays dependency-free; identical requests within ``ADSBLOL_CACHE_TTL_S``
are answered from memory to keep load on the community service low. The API
allows 500 requests a day per address, which :mod:`adsb.providers.budget`
enforces; the static trace and replay files are not metered.
"""

from __future__ import annotations

import json
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .. import config
from ..heatmap import chunk_path
from .base import ProviderError
from .budget import RequestBudget
from .readsb_v2 import (
    Opener,
    ReadsbV2Provider,
    UpstreamNotFound,
    bbox_query_circle,
    haversine_nm,
    in_bbox,
    normalize_hex,
)

__all__ = [
    "ATTRIBUTION",
    "LICENSE",
    "AdsbLolProvider",
    "UpstreamNotFound",
    "bbox_query_circle",
    "decode_trace",
    "haversine_nm",
    "in_bbox",
    "normalize_hex",
    "route_summary",
]

ATTRIBUTION = "adsb.lol contributors (ODbL 1.0)"
LICENSE = "ODbL-1.0"


def decode_trace(payload: dict[str, Any]) -> dict[str, Any]:
    """Expand a readsb trace file into absolute-time points.

    Row layout: ``[dt, lat, lon, alt, gs, track, flags, vrate, aircraft|null,
    source_type, alt_geom, geom_rate, ias, roll]``. Flag bit 0 marks a stale
    position, bit 1 the start of a new leg.
    """

    base = float(payload.get("timestamp") or 0)
    points: list[dict[str, Any]] = []
    flight = None
    for row in payload.get("trace") or []:
        if not isinstance(row, list) or len(row) < 6:
            continue
        flags = int(row[6]) if len(row) > 6 and row[6] is not None else 0
        details = row[8] if len(row) > 8 and isinstance(row[8], dict) else None
        if details and details.get("flight"):
            flight = str(details["flight"]).strip() or flight
        points.append(
            {
                "t": round(base + float(row[0]), 3),
                "lat": row[1],
                "lon": row[2],
                "alt_baro": row[3],
                "gs": row[4],
                "track": row[5],
                "stale": bool(flags & 1),
                "new_leg": bool(flags & 2),
                "baro_rate": row[7] if len(row) > 7 else None,
                "source_type": row[9] if len(row) > 9 else None,
                "alt_geom": row[10] if len(row) > 10 else None,
                "flight": flight,
            }
        )
    return {
        "hex": payload.get("icao"),
        "registration": payload.get("r"),
        "type": payload.get("t"),
        "description": payload.get("desc"),
        "operator": payload.get("ownOp"),
        "year": payload.get("year"),
        "db_flags": payload.get("dbFlags"),
        "points": points,
    }


def route_summary(route: dict[str, Any]) -> dict[str, Any]:
    """Flatten a routeset entry: ``_airports`` -> "SJU - MIA" plus cities."""

    airports = [a for a in route.get("_airports") or [] if isinstance(a, dict)]
    codes = " - ".join(str(a.get("iata") or a.get("icao") or "?") for a in airports)
    cities = " - ".join(str(a.get("location") or "") for a in airports if a.get("location"))
    if codes and route.get("plausible") is False:
        codes = f"?? {codes}"
    return {
        "callsign": route.get("callsign"),
        "route": codes or None,
        "cities": cities or None,
        "plausible": route.get("plausible"),
        "airports": [
            {"iata": a.get("iata"), "icao": a.get("icao"), "location": a.get("location")} for a in airports
        ],
    }


class AdsbLolProvider(ReadsbV2Provider):
    """Live, historical and replay aircraft data from adsb.lol."""

    name = "adsblol"
    label = "adsb.lol"
    license = LICENSE
    attribution = ATTRIBUTION
    home_url = "https://adsb.lol"
    redistributable = True
    user_agent = config.ADSBLOL_USER_AGENT

    def __init__(
        self,
        *,
        api_base: str | None = None,
        site_base: str | None = None,
        cache_dir: Path | None = None,
        budget: RequestBudget | None = None,
        opener: Opener | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir is not None else config.ADSBLOL_CACHE_DIR
        super().__init__(
            api_base=api_base or config.ADSBLOL_API_BASE,
            budget=budget
            or RequestBudget(
                self.name, daily_limit=config.ADSBLOL_DAILY_LIMIT, state_dir=self.cache_dir, clock=clock
            ),
            opener=opener,
            clock=clock,
        )
        self.site_base = (site_base or config.ADSBLOL_SITE_BASE).rstrip("/")
        self.max_radius_nm = config.ADSBLOL_MAX_RADIUS_NM
        self.cache_ttl_s = config.ADSBLOL_CACHE_TTL_S
        self._chunks: OrderedDict[str, bytes] = OrderedDict()

    # ── traces ───────────────────────────────────────────────────────────────
    def fetch_trace(self, hex_id: str, day: date | None = None) -> dict[str, Any]:
        """Full-day trace for one aircraft; today's live file when ``day`` is
        None or today (UTC), otherwise the archived ``globe_history`` file."""

        hex_id = normalize_hex(hex_id)
        today = datetime.fromtimestamp(self._clock(), timezone.utc).date()
        if day is None or day >= today:
            path = f"data/traces/{hex_id[-2:]}/trace_full_{hex_id}.json"
        else:
            path = f"globe_history/{day:%Y/%m/%d}/traces/{hex_id[-2:]}/trace_full_{hex_id}.json"
        url = f"{self.site_base}/{path}"
        decoded = decode_trace(self._json(url, ttl=15))
        decoded["upstream_url"] = url
        return decoded

    # ── replay ───────────────────────────────────────────────────────────────
    def latest_complete_chunk_start(self) -> datetime:
        now = datetime.fromtimestamp(self._clock(), timezone.utc)
        floor = now.replace(minute=(now.minute // 30) * 30, second=0, microsecond=0)
        return floor - timedelta(minutes=30)

    def fetch_heatmap_chunk(self, moment: datetime) -> tuple[str, bytes]:
        """Raw (decompressed) replay chunk containing ``moment``.

        Completed chunks are immutable upstream and are cached on disk; the
        chunk for the current half hour is still growing and is never cached.
        """

        moment = moment.astimezone(timezone.utc)
        rel = chunk_path(moment)
        with self._lock:
            if rel in self._chunks:
                self._chunks.move_to_end(rel)
                return rel, self._chunks[rel]
        chunk_end = moment.replace(minute=(moment.minute // 30) * 30, second=0, microsecond=0) + timedelta(minutes=30)
        complete = chunk_end.timestamp() <= self._clock() - 300
        disk = self.cache_dir / rel
        data: bytes | None = None
        if complete and disk.is_file():
            data = disk.read_bytes()
        if data is None:
            data = self._request(f"{self.site_base}/{rel}", ttl=0, timeout=max(60.0, config.FETCH_TIMEOUT_S))
            if complete:
                try:
                    disk.parent.mkdir(parents=True, exist_ok=True)
                    tmp = disk.with_suffix(".part")
                    tmp.write_bytes(data)
                    tmp.replace(disk)
                except OSError:
                    pass  # the cache is an optimisation only
        if complete:
            with self._lock:
                self._chunks[rel] = data
                while len(self._chunks) > 2:
                    self._chunks.popitem(last=False)
        return rel, data

    # ── routes ───────────────────────────────────────────────────────────────
    def fetch_routes(self, planes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cleaned = []
        for plane in planes[:100]:
            callsign = str(plane.get("callsign") or "").strip().upper()
            if not callsign or not re.match(r"^[A-Z0-9]{2,8}$", callsign):
                continue
            cleaned.append(
                {"callsign": callsign, "lat": float(plane.get("lat") or 0), "lng": float(plane.get("lng") or 0)}
            )
        if not cleaned:
            return []
        body = json.dumps({"planes": cleaned}).encode("utf-8")
        raw = self._request(f"{self.api_base}/api/0/routeset", body=body, ttl=60)
        if not raw.strip():
            return []  # upstream answers 201 with no body when it knows no route
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderError("adsb.lol sent invalid JSON for routeset") from exc
        return [route_summary(item) for item in result if isinstance(item, dict)] if isinstance(result, list) else []
