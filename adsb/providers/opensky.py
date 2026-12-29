"""
OpenSky Network provider (OAuth2 client credentials, anonymous fallback).

Calls the REST API directly (https://openskynetwork.github.io/opensky-api/rest.html)
over stdlib HTTP, so it runs in the app without an extra dependency. OpenSky
meters credits, not requests: a query costs 1 credit up to 25 square degrees, 2
up to 100, 3 up to 400 and 4 beyond. Anonymous use gets 400 credits a day, a
free account 4,000.

An answer without aircraft (``"states": null``) is an empty list. An answer that
is not a state list at all raises :class:`ProviderError`, so "nobody there" and
"no data" stay apart.
"""

from __future__ import annotations

import gzip
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from .. import config
from ..models import StateVector
from .base import AdsbProvider, ProviderError
from .budget import RequestBudget
from .readsb_v2 import FPM_TO_MS, FT_TO_M, KT_TO_MS, Opener, default_opener

ANONYMOUS_CREDITS = 400
ACCOUNT_CREDITS = 4000
# /states/all "position_source" -> readsb "type".
SOURCE_TYPES = {0: "adsb_icao", 1: "other", 2: "mlat", 3: "other"}


def credit_cost(bbox: list[float]) -> int:
    west, south, east, north = bbox[:4]
    area = abs(east - west) * abs(north - south)
    return 1 if area <= 25 else 2 if area <= 100 else 3 if area <= 400 else 4


def _unscaled(value: Any, factor: float, digits: int = 1) -> float | None:
    return round(float(value) / factor, digits) if isinstance(value, (int, float)) else None


class OpenSkyProvider(AdsbProvider):
    """Live state vectors from the OpenSky Network REST API."""

    name = "opensky"
    label = "OpenSky Network"
    license = "OpenSky Network non-commercial research use"
    attribution = "The OpenSky Network"
    home_url = "https://opensky-network.org"
    redistributable = False

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        *,
        api_base: str | None = None,
        token_url: str | None = None,
        budget: RequestBudget | None = None,
        opener: Opener | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.client_id = config.OPENSKY_CLIENT_ID if client_id is None else client_id
        self.client_secret = config.OPENSKY_CLIENT_SECRET if client_secret is None else client_secret
        self.api_base = (api_base or config.OPENSKY_API_BASE).rstrip("/")
        self.token_url = token_url or config.OPENSKY_TOKEN_URL
        self.budget = budget or RequestBudget(
            self.name if not self.has_account else f"{self.name}-account",
            min_interval_s=5.0 if self.has_account else 10.0,
            daily_limit=ACCOUNT_CREDITS if self.has_account else ANONYMOUS_CREDITS,
            state_dir=config.CACHE_DIR,
            clock=clock,
        )
        self._open = opener or default_opener
        self._clock = clock
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()

    @property
    def has_account(self) -> bool:
        return bool(self.client_id and self.client_secret)

    # ── transport ────────────────────────────────────────────────────────────
    def _access_token(self) -> str:
        with self._lock:
            if self._token and self._clock() < self._token[1]:
                return self._token[0]
            body = urllib.parse.urlencode(
                {
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                }
            ).encode()
            request = urllib.request.Request(
                self.token_url,
                data=body,
                headers={
                    "User-Agent": config.ADSB_USER_AGENT,
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                method="POST",
            )
            try:
                _status, _headers, raw = self._open(request, config.LIVE_TIMEOUT_S)
                payload = json.loads(raw)
                token = str(payload["access_token"])
                lifetime = float(payload.get("expires_in", 1800))
            except urllib.error.HTTPError as exc:
                # The body can echo the client id; keep only the status.
                raise ProviderError(f"OpenSky refused the client credentials (HTTP {exc.code})") from None
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise ProviderError("OpenSky token request failed") from exc
            self._token = (token, self._clock() + max(30.0, lifetime - 60))
            return token

    def _states(self, bbox: list[float], *, keep: int, attempts: int, timeout: float) -> dict[str, Any]:
        west, south, east, north = bbox[:4]
        # OpenSky names its corners; there is no positional bbox to get wrong.
        query = urllib.parse.urlencode({"lamin": south, "lomin": west, "lamax": north, "lomax": east})
        url = f"{self.api_base}/states/all?{query}"
        last_exc: Exception | None = None
        for attempt in range(max(1, attempts)):
            headers = {"User-Agent": config.ADSB_USER_AGENT, "Accept-Encoding": "gzip"}
            if self.has_account:
                headers["Authorization"] = f"Bearer {self._access_token()}"
            # A retry has to wait out the feed's minimum interval too.
            self.budget.acquire(credit_cost(bbox), keep=keep, max_wait_s=12.0 if attempt else 2.0)
            try:
                _status, response_headers, raw = self._open(urllib.request.Request(url, headers=headers), timeout)
            except urllib.error.HTTPError as exc:
                error_headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
                if exc.code == 401:
                    self._token = None  # expired early; the next poll asks for a new one
                if exc.code < 500:
                    if exc.code in (403, 429):
                        try:
                            pause: float | None = float(error_headers.get("x-rate-limit-retry-after-seconds", ""))
                        except ValueError:
                            pause = None
                        self.budget.penalize(pause)
                    raise ProviderError(f"OpenSky returned HTTP {exc.code}") from exc
                last_exc = exc
                continue
            except (urllib.error.URLError, OSError, TimeoutError) as exc:
                last_exc = exc
                continue
            self.budget.note_headers(response_headers)
            self.budget.succeeded()
            try:
                if raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                payload = json.loads(raw)
            except (ValueError, OSError, EOFError) as exc:
                raise ProviderError("OpenSky sent an unreadable answer") from exc
            if not isinstance(payload, dict) or "states" not in payload or not isinstance(payload.get("time"), int):
                raise ProviderError("OpenSky sent no state list")
            return payload
        raise ProviderError(f"OpenSky request failed after {attempts} attempts: {last_exc}")

    # ── contract ─────────────────────────────────────────────────────────────
    def fetch_states(self, bbox: list[float]) -> list[StateVector]:
        payload = self._states(bbox, keep=0, attempts=config.FETCH_RETRIES, timeout=config.FETCH_TIMEOUT_S)
        return [self._to_state_vector(row) for row in payload["states"] or [] if len(row) >= 17]

    def fetch_area(self, bbox: list[float], *, keep: int = 0) -> dict[str, Any]:
        payload = self._states(bbox, keep=keep, attempts=1, timeout=config.LIVE_TIMEOUT_S)
        now_s = float(payload["time"])
        rows = [self._to_state_vector(row) for row in payload["states"] or [] if len(row) >= 17]
        return {"now_s": now_s, "aircraft": [self._to_readsb(s, now_s) for s in rows if s.latitude is not None]}

    def _to_state_vector(self, row: list[Any]) -> StateVector:
        source = row[16]
        return StateVector(
            icao24=str(row[0]).strip().lower(),
            callsign=(row[1] or "").strip() or None,
            origin_country=row[2],
            time_position=row[3],
            last_contact=row[4],
            longitude=row[5],
            latitude=row[6],
            baro_altitude=row[7],
            on_ground=bool(row[8]),
            velocity=row[9],
            true_track=row[10],
            vertical_rate=row[11],
            geo_altitude=row[13],
            squawk=row[14],
            position_source=source,
            provider=self.name,
            source_type=SOURCE_TYPES.get(source) if isinstance(source, int) else None,
            license=self.license,
        )

    @staticmethod
    def _to_readsb(state: StateVector, now_s: float) -> dict[str, Any]:
        """The same record in readsb's shape and units, for fusion with the other feeds."""

        record: dict[str, Any] = {
            "hex": state.icao24,
            "type": state.source_type,
            "flight": state.callsign,
            "origin_country": state.origin_country,
            "lat": state.latitude,
            "lon": state.longitude,
            "alt_baro": "ground" if state.on_ground else _unscaled(state.baro_altitude, FT_TO_M, 0),
            "alt_geom": _unscaled(state.geo_altitude, FT_TO_M, 0),
            "gs": _unscaled(state.velocity, KT_TO_MS),
            "track": state.true_track,
            "baro_rate": _unscaled(state.vertical_rate, FPM_TO_MS, 0),
            "squawk": state.squawk,
            "seen_pos": max(0.0, now_s - state.time_position) if state.time_position else None,
            "seen": max(0.0, now_s - state.last_contact) if state.last_contact else None,
        }
        return {key: value for key, value in record.items() if value is not None}
