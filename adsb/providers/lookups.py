"""Route and airframe lookups from keyless community databases.

* adsbdb (https://www.adsbdb.com) — a callsign's scheduled route;
* hexdb.io (https://hexdb.io) — registration, type and owner of an address.

Both describe a schedule or a registry entry, not this flight. A route the
aircraft is nowhere near is returned with ``plausible: False``. Answers are
cached on disk, "unknown" included, so an aircraft is looked up about once a week.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from .. import config
from .base import ProviderError
from .budget import RequestBudget
from .readsb_v2 import HEX_RE, Opener, default_opener, haversine_nm

CALLSIGN_RE = re.compile(r"^[A-Z0-9]{2,8}$")
KNOWN_TTL_S = 7 * 86_400.0
UNKNOWN_TTL_S = 86_400.0


class LookupCache:
    """Small key/value store; any failure only means asking again."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=2.0)
        conn.execute("CREATE TABLE IF NOT EXISTS lookups (key TEXT PRIMARY KEY, stored REAL, value TEXT)")
        return conn

    def get(self, key: str) -> tuple[bool, Any]:
        """``(found, value)``; a found ``None`` is a remembered "unknown"."""

        try:
            with self._lock, closing(self._connect()) as conn:
                row = conn.execute("SELECT stored, value FROM lookups WHERE key = ?", (key,)).fetchone()
        except (sqlite3.Error, OSError):
            return False, None
        if row is None:
            return False, None
        value = json.loads(row[1])
        ttl = UNKNOWN_TTL_S if value is None else KNOWN_TTL_S
        return (True, value) if self._clock() - row[0] < ttl else (False, None)

    def put(self, key: str, value: Any) -> None:
        try:
            with self._lock, closing(self._connect()) as conn, conn:
                conn.execute(
                    "INSERT OR REPLACE INTO lookups VALUES (?, ?, ?)", (key, self._clock(), json.dumps(value))
                )
        except (sqlite3.Error, OSError):
            pass  # only a cache: the answer is still used, and looked up again next time


class LookupService:
    def __init__(
        self,
        *,
        cache_path: Path | None = None,
        opener: Opener | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.cache = LookupCache(cache_path or config.CACHE_DIR / "lookups.sqlite", clock)
        self._open = opener or default_opener
        self._budgets = {
            "adsbdb": RequestBudget("adsbdb", min_interval_s=0.2, clock=clock),
            "hexdb": RequestBudget("hexdb", min_interval_s=0.5, clock=clock),
        }

    def _get(self, service: str, url: str) -> Any:
        """Decoded JSON, or None where the service says it does not know."""

        budget = self._budgets[service]
        budget.acquire()
        request = urllib.request.Request(url, headers={"User-Agent": config.ADSB_USER_AGENT})
        try:
            status, _headers, raw = self._open(request, config.LIVE_TIMEOUT_S)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code in (403, 429):
                budget.penalize()
            raise ProviderError(f"{service} returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise ProviderError(f"{service} request failed") from exc
        if status == 404:
            return None
        if status >= 400:
            raise ProviderError(f"{service} returned HTTP {status}")
        budget.succeeded()
        try:
            return json.loads(raw)
        except ValueError as exc:
            raise ProviderError(f"{service} sent invalid JSON") from exc

    def route(self, callsign: str, lat: float | None = None, lon: float | None = None) -> dict[str, Any] | None:
        """Route summary in the shape of ``adsblol.route_summary``; None when unknown."""

        callsign = (callsign or "").strip().upper()
        if not CALLSIGN_RE.match(callsign):
            return None
        found, stored = self.cache.get(f"route:{callsign}")
        if not found:
            payload = self._get("adsbdb", f"{config.ADSBDB_API_BASE}/callsign/{callsign}")
            response = payload.get("response") if isinstance(payload, dict) else None
            stored = response.get("flightroute") if isinstance(response, dict) else None
            self.cache.put(f"route:{callsign}", stored)
        if not isinstance(stored, dict):
            return None
        ends = [stored.get("origin"), stored.get("destination")]
        if not all(isinstance(end, dict) for end in ends):
            return None
        plausible = _near_route(ends, lat, lon)
        codes = " - ".join(str(end.get("iata_code") or end.get("icao_code") or "?") for end in ends)
        return {
            "callsign": callsign,
            "route": f"?? {codes}" if plausible is False else codes,
            "cities": " - ".join(str(end.get("municipality") or "") for end in ends if end.get("municipality")) or None,
            "plausible": plausible,
            "airports": [
                {"iata": end.get("iata_code"), "icao": end.get("icao_code"), "location": end.get("municipality")}
                for end in ends
            ],
            "source": "adsbdb",
        }

    def airframe(self, hex_id: str) -> dict[str, Any] | None:
        """Registry details in readsb keys (``r``, ``t``, ``desc``, ``ownOp``); None when unknown."""

        hex_id = (hex_id or "").strip().lower()
        if not HEX_RE.match(hex_id) or hex_id.startswith("~"):
            return None  # a non-ICAO address has no registry entry
        found, stored = self.cache.get(f"airframe:{hex_id}")
        if not found:
            payload = self._get("hexdb", f"{config.HEXDB_API_BASE}/aircraft/{hex_id}")
            stored = None
            if isinstance(payload, dict) and payload.get("Registration"):
                stored = {
                    "r": payload.get("Registration"),
                    "t": payload.get("ICAOTypeCode"),
                    "desc": " ".join(str(payload.get(k) or "") for k in ("Manufacturer", "Type")).strip(),
                    "ownOp": payload.get("RegisteredOwners"),
                }
                stored = {key: value for key, value in stored.items() if value}
            self.cache.put(f"airframe:{hex_id}", stored)
        return stored if isinstance(stored, dict) else None


def _near_route(ends: list[dict[str, Any]], lat: float | None, lon: float | None) -> bool | None:
    """Whether the aircraft is roughly between the two airports; None if that cannot be told."""

    points = [(end.get("latitude"), end.get("longitude")) for end in ends]
    if lat is None or lon is None or any(a is None or b is None for a, b in points):
        return None
    (lat1, lon1), (lat2, lon2) = points
    direct = haversine_nm(lat1, lon1, lat2, lon2)
    via = haversine_nm(lat1, lon1, lat, lon) + haversine_nm(lat, lon, lat2, lon2)
    return via <= direct * 1.25 + 60
