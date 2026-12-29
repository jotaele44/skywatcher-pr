"""Shared client for feeds that speak the readsb / ADS-B Exchange "v2" JSON.

adsb.lol, adsb.fi and FlyItalyADSB answer the same record shape (``ac`` list,
altitudes in feet, speeds in knots, ``~`` in front of non-ICAO addresses), so
transport, caching, budgets and unit conversion live here once. A subclass names
the feed and says how its URLs are built.

Transport is stdlib ``urllib`` so the core stays dependency-free.
"""

from __future__ import annotations

import gzip
import json
import math
import re
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from .. import config
from ..models import StateVector
from .base import AdsbProvider, ProviderError
from .budget import RequestBudget

HEX_RE = re.compile(r"^~?[0-9a-f]{6}$")
FT_TO_M = 0.3048
KT_TO_MS = 0.514444
FPM_TO_MS = 0.00508
EARTH_RADIUS_NM = 3440.065


class UpstreamNotFound(ProviderError):
    """The feed answered 404/410: no data exists for this request."""


Opener = Callable[[urllib.request.Request, float], tuple[int, dict[str, str], bytes]]


def default_opener(request: urllib.request.Request, timeout: float) -> tuple[int, dict[str, str], bytes]:
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https bases
        headers = {key.lower(): value for key, value in response.headers.items()}
        return response.status, headers, response.read()


def normalize_hex(value: str) -> str:
    candidate = (value or "").strip().lower()
    if not HEX_RE.match(candidate):
        raise ProviderError(f"invalid ICAO hex address: {value!r}")
    return candidate


def haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_NM * math.asin(min(1.0, math.sqrt(a)))


def bbox_query_circle(bbox: list[float], max_radius_nm: float) -> dict[str, Any]:
    """Smallest centred circle covering ``bbox`` (west, south, east, north),
    clamped to the upstream radius cap."""

    west, south, east, north = (float(v) for v in bbox[:4])
    if not (-90 <= south < north <= 90) or not (-180 <= west <= 180 and -180 <= east <= 180):
        raise ProviderError(f"invalid bbox: {bbox!r}")
    span = east - west if east >= west else east + 360 - west
    lon = west + span / 2
    if lon > 180:
        lon -= 360
    lat = (south + north) / 2
    needed = max(
        haversine_nm(lat, lon, corner_lat, corner_lon)
        for corner_lat in (south, north)
        for corner_lon in (west, east)
    )
    radius = min(math.ceil(needed), max_radius_nm)
    return {
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "radius_nm": radius,
        "required_radius_nm": round(needed, 1),
        "complete": needed <= max_radius_nm,
    }


def in_bbox(lat: Any, lon: Any, bbox: list[float]) -> bool:
    if lat is None or lon is None:
        return False
    west, south, east, north = bbox[:4]
    if not south <= lat <= north:
        return False
    return west <= lon <= east if west <= east else (lon >= west or lon <= east)


def _scaled(value: Any, factor: float) -> float | None:
    return round(float(value) * factor, 2) if isinstance(value, (int, float)) else None


def readsb_to_state(
    ac: dict[str, Any], now_s: float, *, provider: str, license_id: str | None = None
) -> StateVector:
    """One readsb record as an SI-unit :class:`StateVector`.

    A leading ``~`` (TIS-B, ADS-R and other non-ICAO addresses) is kept:
    without it the record would merge with whichever real airframe owns those
    six digits.
    """

    seen_pos = ac.get("seen_pos")
    seen = ac.get("seen")
    alt_baro = ac.get("alt_baro")
    sources = ac.get("sources")
    flags = ac.get("dbFlags")
    return StateVector(
        icao24=str(ac.get("hex", "")).strip().lower(),
        callsign=(str(ac.get("flight") or "").strip() or None),
        origin_country=ac.get("origin_country"),
        time_position=int(now_s - seen_pos) if isinstance(seen_pos, (int, float)) else None,
        last_contact=int(now_s - seen) if isinstance(seen, (int, float)) else None,
        longitude=ac.get("lon"),
        latitude=ac.get("lat"),
        baro_altitude=_scaled(alt_baro, FT_TO_M),
        on_ground=alt_baro == "ground",
        velocity=_scaled(ac.get("gs"), KT_TO_MS),
        true_track=ac.get("track"),
        vertical_rate=_scaled(ac.get("baro_rate", ac.get("geom_rate")), FPM_TO_MS),
        geo_altitude=_scaled(ac.get("alt_geom"), FT_TO_M),
        squawk=ac.get("squawk"),
        position_source=None,
        provider=str(ac.get("position_feed") or provider),
        registration=ac.get("r") or None,
        aircraft_type=ac.get("t") or None,
        db_flags=int(flags) if isinstance(flags, (int, float)) else None,
        source_type=ac.get("type") or None,
        sources=list(sources) if sources else None,
        license=license_id,
        position_conflict=bool(ac.get("position_conflict")),
    )


class ReadsbV2Provider(AdsbProvider):
    """One feed that serves readsb v2 JSON."""

    max_radius_nm: float = 250.0
    cache_ttl_s: float = 2.0
    user_agent: str = config.ADSB_USER_AGENT

    def __init__(
        self,
        *,
        api_base: str,
        budget: RequestBudget | None = None,
        opener: Opener | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.api_base = api_base.rstrip("/")
        self.budget = budget or RequestBudget(self.name, clock=clock)
        self._open = opener or default_opener
        self._clock = clock
        self._memo: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
        self._lock = threading.Lock()

    # ── URLs (a subclass overrides what its feed spells differently) ─────────
    def point_url(self, lat: float, lon: float, radius_nm: float) -> str:
        return f"{self.api_base}/v2/point/{lat}/{lon}/{radius_nm:g}"

    def hex_url(self, hex_id: str) -> str:
        return f"{self.api_base}/v2/hex/{hex_id}"

    def military_url(self) -> str:
        return f"{self.api_base}/v2/mil"

    def extra_headers(self) -> dict[str, str]:
        return {}

    # ── transport ────────────────────────────────────────────────────────────
    def _request(
        self,
        url: str,
        *,
        body: bytes | None = None,
        ttl: float | None = None,
        timeout: float | None = None,
        attempts: int | None = None,
        keep: int = 0,
    ) -> bytes:
        ttl = self.cache_ttl_s if ttl is None else ttl
        key = url if body is None else f"{url}\n{body!r}"
        now = self._clock()
        if ttl > 0:
            with self._lock:
                cached = self._memo.get(key)
                if cached and now - cached[0] < ttl:
                    return cached[1]
        # Only the API host carries the allowance; static files are not metered.
        budget = self.budget if url.startswith(f"{self.api_base}/") else None
        headers = {"User-Agent": self.user_agent, "Accept-Encoding": "gzip", **self.extra_headers()}
        if body is not None:
            headers["Content-Type"] = "application/json"
        tries = max(1, config.FETCH_RETRIES if attempts is None else attempts)
        last_exc: Exception | None = None
        for attempt in range(tries):
            if budget:
                budget.acquire(keep=keep)
            request = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
            try:
                status, response_headers, raw = self._open(request, timeout or config.FETCH_TIMEOUT_S)
            except urllib.error.HTTPError as exc:
                error_headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
                self._refuse(exc.code, error_headers, url, budget, exc)
                last_exc = exc
            except (urllib.error.URLError, OSError, TimeoutError) as exc:
                last_exc = exc
            else:
                self._refuse(status, response_headers, url, budget, None)
                if status < 500:
                    if budget:
                        budget.note_headers(response_headers)
                        budget.succeeded()
                    if response_headers.get("content-encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
                        try:
                            raw = gzip.decompress(raw)
                        except (OSError, EOFError) as exc:
                            raise ProviderError(f"{self.label} sent an unreadable gzip body for {url}") from exc
                    if ttl > 0:
                        with self._lock:
                            self._memo[key] = (now, raw)
                            while len(self._memo) > 64:
                                self._memo.popitem(last=False)
                    return raw
                last_exc = ProviderError(f"{self.label} returned HTTP {status} for {url}")
            if attempt < tries - 1:
                time.sleep(0.5 * (attempt + 1))
        raise ProviderError(f"{self.label} request failed after {tries} attempts: {last_exc}")

    def _refuse(
        self,
        status: int,
        headers: dict[str, str],
        url: str,
        budget: RequestBudget | None,
        cause: Exception | None,
    ) -> None:
        """Raise for a 4xx answer. Never retried: repeating a refused request
        only adds to the load, or the strikes, that caused the refusal."""

        if status in (404, 410):
            raise UpstreamNotFound(f"{self.label} returned HTTP {status} for {url}") from cause
        if 400 <= status < 500:
            if budget:
                budget.note_headers(headers)
                if status in (401, 403, 429):
                    try:
                        retry_after: float | None = float(headers.get("retry-after", ""))
                    except ValueError:
                        retry_after = None
                    budget.penalize(retry_after)
            raise ProviderError(f"{self.label} returned HTTP {status} for {url}") from cause

    def _json(self, url: str, **kwargs: Any) -> Any:
        raw = self._request(url, **kwargs)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderError(f"{self.label} sent invalid JSON for {url}") from exc

    def _records(self, url: str, **kwargs: Any) -> dict[str, Any]:
        payload = self._json(url, **kwargs)
        if not isinstance(payload, dict) or not isinstance(payload.get("ac"), list):
            # "No aircraft" is an empty list. Anything else is not an answer.
            raise ProviderError(f"{self.label} sent no aircraft list for {url}")
        payload["ac"] = [ac for ac in payload["ac"] if isinstance(ac, dict) and ac.get("hex")]
        return payload

    # ── live aircraft ────────────────────────────────────────────────────────
    def fetch_area(self, bbox: list[float], *, keep: int = 0) -> dict[str, Any]:
        circle = bbox_query_circle(bbox, self.max_radius_nm)
        payload = self._records(
            self.point_url(circle["lat"], circle["lon"], circle["radius_nm"]),
            attempts=1, timeout=config.LIVE_TIMEOUT_S, ttl=0, keep=keep,
        )
        return {
            "now_s": (payload.get("now") or self._clock() * 1000) / 1000,
            "aircraft": [ac for ac in payload["ac"] if in_bbox(ac.get("lat"), ac.get("lon"), bbox)],
        }

    def fetch_aircraft(
        self,
        bbox: list[float],
        *,
        military: bool = False,
        hexes: list[str] | None = None,
        **request: Any,
    ) -> dict[str, Any]:
        """Aircraft inside ``bbox`` plus any explicitly requested ``hexes``."""

        circle = bbox_query_circle(bbox, self.max_radius_nm)
        if military:
            url = self.military_url()
            coverage = {"mode": "military_global", "complete": True}
        else:
            url = self.point_url(circle["lat"], circle["lon"], circle["radius_nm"])
            coverage = {"mode": "point_radius", **circle}
        payload = self._records(url, **request)
        aircraft = [ac for ac in payload["ac"] if in_bbox(ac.get("lat"), ac.get("lon"), bbox)]
        seen = {ac.get("hex") for ac in aircraft}
        for hex_id in [normalize_hex(h) for h in (hexes or [])][:20]:
            if hex_id in seen:
                continue
            for ac in self.fetch_hex(hex_id, **request):
                if ac.get("hex") not in seen:
                    aircraft.append({**ac, "outside_view": True})
                    seen.add(ac.get("hex"))
        return {
            "now": payload.get("now"),
            "aircraft": aircraft,
            "upstream_total": payload.get("total"),
            "coverage": coverage,
            "upstream_url": url,
        }

    def fetch_hex(self, hex_id: str, **request: Any) -> list[dict[str, Any]]:
        return self._records(self.hex_url(normalize_hex(hex_id)), **request)["ac"]

    def fetch_states(self, bbox: list[float]) -> list[StateVector]:
        """Poller contract: SI-unit state vectors (OpenSky conventions)."""

        result = self.fetch_aircraft(bbox)
        now_s = (result.get("now") or self._clock() * 1000) / 1000
        return [
            readsb_to_state(ac, now_s, provider=self.name, license_id=self.license)
            for ac in result["aircraft"]
        ]
