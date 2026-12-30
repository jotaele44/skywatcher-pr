"""The one place that polls the live ADS-B feeds.

Every map tab and the recorder read the same fused snapshot, so opening more
tabs costs no upstream requests. Feeds and their share of the work:

* adsb.fi — primary, every 5 s;
* OpenSky — a second, independent network, every 10 min anonymously or every
  minute with an account, which is what its daily credits pay for;
* adsb.lol — every 5 min; it takes over when adsb.fi fails, first quickly, then
  at whatever pace makes the rest of its 500 daily requests last;
* FlyItalyADSB — every 30 s, only with a key.

Polling runs while someone looks at the map or the recorder is on, and stops a
minute after neither is true. The recorder thins what it stores (see
:func:`should_record`) and logs when each feed was answering, so a gap in the
data can be told from an empty sky.
"""

from __future__ import annotations

import logging
import math
import os
import sqlite3
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from . import config
from .fusion import FeedReport, fuse
from .providers import get_provider
from .providers.base import AdsbProvider, ProviderError
from .providers.budget import BudgetExceeded
from .providers.lookups import LookupService
from .providers.readsb_v2 import ReadsbV2Provider, haversine_nm, in_bbox, readsb_to_state

logger = logging.getLogger(__name__)

PRIMARY_INTERVAL_S = 5.0
OPENSKY_ANONYMOUS_INTERVAL_S = 600.0
OPENSKY_ACCOUNT_INTERVAL_S = 60.0
BACKUP_INTERVAL_S = 300.0
FAILOVER_INTERVAL_S = 30.0
OPTIONAL_INTERVAL_S = 30.0
# adsb.lol requests a day that background polling leaves for lookups by a person.
LOOKUP_RESERVE = 100
# While the main feed is down, aircraft on the map matter more than lookups.
OUTAGE_RESERVE = 10
# Above this many spare requests a failover may poll fast; below, they must last.
FAILOVER_FAST_ABOVE = 200
PRIMARY_LOST_AFTER_S = 30.0

LIVE_MAX_AGE_S = 120.0
IDLE_AFTER_S = 60.0
LOG_EVERY_S = 60.0
MAX_EXTRA_HEXES = 3
PARKED_INTERVAL_S = 900

FEED_ERROR = "The feed could not be reached or returned an error; details are in the backend log."


class RecorderError(RuntimeError):
    """The recorder could not start; the message is safe to show."""


class _Sink(Protocol):
    def open(self) -> None:
        """Create or upgrade the database."""

    def write(self, states: list[Any], now_s: float) -> int:
        """Store positions; the number written."""

    def note_state(self, source: str, up: bool, now_s: float) -> None:
        """Log whether a feed, or the recorder, is running."""

    def close(self) -> None:
        """Release the database."""


# ── what is worth storing ────────────────────────────────────────────────────
def _angle(a: Any, b: Any) -> float:
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return 0.0
    return abs((a - b + 180) % 360 - 180)


def should_record(previous: dict[str, Any] | None, current: dict[str, Any]) -> bool:
    """Whether ``current`` adds enough to the stored track.

    Both carry ``t`` (position time) plus readsb fields. Steady flight: a point
    every 30 s. Below 10,000 ft, climbing, descending or turning: every 10 s.
    Parked: a point when it moves, else every 15 minutes, so "still there" and
    "gone" can be told apart.
    """

    if previous is None:
        return True
    gap_s = current["t"] - previous["t"]
    if gap_s <= 0:
        return False  # the same report again, or an older one from a slower feed
    altitude = current.get("alt_baro")
    if (altitude == "ground") != (previous.get("alt_baro") == "ground"):
        return True
    if altitude == "ground":
        moved_nm = haversine_nm(previous["lat"], previous["lon"], current["lat"], current["lon"])
        return gap_s >= PARKED_INTERVAL_S or (gap_s >= 10 and moved_nm > 0.03)
    rate = current.get("baro_rate", current.get("geom_rate"))
    manoeuvring = (
        (isinstance(altitude, (int, float)) and altitude < 10_000)
        or (isinstance(rate, (int, float)) and abs(rate) > 500)
        or _angle(previous.get("track"), current.get("track")) > 10
    )
    return gap_s >= (10 if manoeuvring else 30)


# ── one recorder per database ────────────────────────────────────────────────
class RecorderLock:
    """Advisory lock file next to the database. The system drops it if the process dies."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._handle: Any = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")  # noqa: SIM115 - held for the lock's lifetime
        try:
            if os.name == "nt":  # pragma: no cover - Windows only
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is not None:
            self._handle.close()  # closing drops the lock on every platform
            self._handle = None


@dataclass
class Feed:
    """One provider and how its polls are going."""

    provider: AdsbProvider
    role: str  # primary | secondary | backup | optional
    report: FeedReport | None = None
    last_attempt: float = float("-inf")
    last_success: float | None = None
    failing_since: float | None = None
    retry_at: float = 0.0
    waiting: bool = False
    kept: int = 0  # requests the last poll had to leave unspent
    in_flight: bool = False
    logged_at: float = float("-inf")
    logged_up: bool | None = None

    @property
    def name(self) -> str:
        return self.provider.name


def default_feeds() -> list[Feed]:
    feeds = [
        Feed(get_provider("adsbfi"), "primary"),
        Feed(get_provider("opensky"), "secondary"),
        Feed(get_provider("adsblol"), "backup"),
    ]
    if config.FLYITALYADSB_API_KEY:
        feeds.append(Feed(get_provider("flyitalyadsb"), "optional"))
    return feeds


def area_bbox(lat: float, lon: float, radius_nm: float) -> list[float]:
    dlat = radius_nm / 60
    dlon = radius_nm / (60 * max(0.05, math.cos(math.radians(lat))))
    return [lon - dlon, lat - dlat, lon + dlon, lat + dlat]


class Collector:
    def __init__(
        self,
        feeds: list[Feed] | None = None,
        *,
        db_path: Path | Callable[[], Path] | None = None,
        lookups: LookupService | None = None,
        area: tuple[float, float, float] | None = None,
        clock: Callable[[], float] = time.time,
        sink_factory: Callable[[Path], _Sink] | None = None,
    ) -> None:
        self.feeds = default_feeds() if feeds is None else feeds
        self.lookups = lookups or LookupService()
        self.lat, self.lon, self.radius_nm = area or (config.AREA_LAT, config.AREA_LON, config.AREA_RADIUS_NM)
        self._db_path = db_path
        self._sink_factory = sink_factory
        self._clock = clock
        self._cond = threading.Condition(threading.RLock())
        self._thread: threading.Thread | None = None
        self._pool: ThreadPoolExecutor | None = None
        self._stop = threading.Event()
        self._demand_at = float("-inf")
        # recorder
        self._sink: _Sink | None = None
        self._recorder_lock: RecorderLock | None = None
        self._recording_since: float | None = None
        self._rows_written = 0
        self._recorder_error: str | None = None
        self._recorder_logged_at = float("-inf")
        self._last_points: dict[str, dict[str, Any]] = {}
        self._record_guard = threading.Lock()

    # ── schedule ─────────────────────────────────────────────────────────────
    def _primary_lost(self, now: float) -> bool:
        primary = next((feed for feed in self.feeds if feed.role == "primary"), None)
        if primary is None:
            return True
        return primary.failing_since is not None and now - primary.failing_since >= PRIMARY_LOST_AFTER_S

    def interval(self, feed: Feed, now: float) -> float:
        if feed.role == "primary":
            return PRIMARY_INTERVAL_S
        if feed.role == "secondary":
            has_account = bool(getattr(feed.provider, "has_account", False))
            return OPENSKY_ACCOUNT_INTERVAL_S if has_account else OPENSKY_ANONYMOUS_INTERVAL_S
        if feed.role == "backup":
            if not self._primary_lost(now):
                return BACKUP_INTERVAL_S
            budget, keep = feed.provider.budget, self._reserve(feed, now)
            spare = budget.remaining()
            if spare is None or spare - keep > FAILOVER_FAST_ABOVE:
                return FAILOVER_INTERVAL_S
            return max(FAILOVER_INTERVAL_S, budget.sustainable_interval(keep=keep))
        return OPTIONAL_INTERVAL_S

    def _reserve(self, feed: Feed, now: float) -> int:
        """Requests a background poll of ``feed`` must leave for lookups."""

        if feed.role != "backup":
            return 0
        spare = feed.provider.budget.remaining()
        if spare is not None and spare <= LOOKUP_RESERVE and self._primary_lost(now):
            return OUTAGE_RESERVE
        return LOOKUP_RESERVE

    def _active(self, now: float) -> bool:
        return self._recording_since is not None or now - self._demand_at < IDLE_AFTER_S

    def due(self, now: float) -> list[Feed]:
        with self._cond:
            if not self._active(now):
                return []
            return [
                feed
                for feed in self.feeds
                if not feed.in_flight
                # A pause that only protected the reserve ends when the reserve shrinks.
                and (now >= feed.retry_at or (feed.waiting and self._reserve(feed, now) < feed.kept))
                and now - feed.last_attempt >= self.interval(feed, now)
            ]

    # ── polling ──────────────────────────────────────────────────────────────
    def poll(self, feed: Feed) -> None:
        """Ask one feed once, then update the snapshot and the recorder."""

        with self._cond:
            feed.in_flight = True
            feed.last_attempt = self._clock()
            feed.kept = keep = self._reserve(feed, feed.last_attempt)
        up = False
        try:
            answer = feed.provider.fetch_area(area_bbox(self.lat, self.lon, self.radius_nm), keep=keep)
            report = FeedReport(feed.name, self._feed_time(answer["now_s"]), self._inside(answer["aircraft"]))
            with self._cond:
                feed.report = report
                feed.last_success = self._clock()
                feed.failing_since = None
                feed.waiting = False
                feed.retry_at = 0.0
            up = True
        except BudgetExceeded as exc:
            logger.info("ADS-B feed %s not asked: %s", feed.name, exc)
            with self._cond:
                feed.waiting = True
                feed.retry_at = exc.retry_at
                feed.last_attempt = float("-inf")  # nothing was sent; only retry_at counts
                feed.failing_since = feed.failing_since or self._clock()
        except Exception as exc:  # noqa: BLE001 - one bad answer must not stop the loop
            level = logging.WARNING if isinstance(exc, ProviderError) else logging.ERROR
            logger.log(level, "ADS-B feed %s failed: %s", feed.name, " ".join(str(exc).split()))
            with self._cond:
                feed.waiting = False
                feed.failing_since = feed.failing_since or self._clock()
        finally:
            with self._cond:
                feed.in_flight = False
                self._cond.notify_all()
        self._record(feed, up)

    def _feed_time(self, feed_now_s: float) -> float:
        """The feed's own clock, unless this computer's clock disagrees with it.

        Ages are what matter; a computer whose clock is minutes off would
        otherwise discard every position as too old.
        """

        local = self._clock()
        return feed_now_s if abs(feed_now_s - local) <= 30 else local

    def _inside(self, aircraft: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            ac
            for ac in aircraft
            if isinstance(ac.get("lat"), (int, float))
            and isinstance(ac.get("lon"), (int, float))
            and haversine_nm(self.lat, self.lon, ac["lat"], ac["lon"]) <= self.radius_nm + 0.5
        ]

    def reports(self) -> list[FeedReport]:
        with self._cond:
            return [feed.report for feed in self.feeds if feed.report is not None]

    def snapshot(self) -> list[dict[str, Any]]:
        return fuse(self.reports(), self._clock(), max_age_s=LIVE_MAX_AGE_S)

    # ── background thread ────────────────────────────────────────────────────
    def _ensure_running(self) -> None:
        with self._cond:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._pool = ThreadPoolExecutor(max_workers=max(1, len(self.feeds)), thread_name_prefix="adsb-poll")
            self._thread = threading.Thread(target=self._run, name="adsb-collector", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        pool = self._pool
        assert pool is not None
        while not self._stop.is_set():
            for feed in self.due(self._clock()):
                feed.in_flight = True  # claimed here, before the pool gets to it
                try:
                    pool.submit(self.poll, feed)
                except RuntimeError:  # shutting down
                    return
            self._stop.wait(0.5)

    def shutdown(self) -> None:
        self._stop.set()
        thread, pool = self._thread, self._pool
        if thread is not None:
            thread.join(timeout=5)
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
        self.stop_recording()

    # ── live view ────────────────────────────────────────────────────────────
    def covers(self, bbox: list[float]) -> bool:
        west, south, east, north = bbox[:4]
        return west <= east and all(
            haversine_nm(self.lat, self.lon, lat, lon) <= self.radius_nm for lat in (south, north) for lon in (west, east)
        )

    def _newest_success(self) -> float:
        return max((feed.last_success for feed in self.feeds if feed.last_success is not None), default=float("-inf"))

    def _wait_for_data(self) -> bool:
        """True once some feed has answered recently; asks and waits if none has."""

        self._demand_at = asked = self._clock()
        self._ensure_running()
        deadline = time.monotonic() + config.LIVE_TIMEOUT_S + 2
        with self._cond:
            while self._clock() - self._newest_success() > LIVE_MAX_AGE_S / 2:
                # Every feed that could answer has now tried and failed.
                if all(not f.in_flight and (f.last_attempt >= asked or self._not_due(f)) for f in self.feeds):
                    return False
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(min(left, 0.5))
            return True

    def _not_due(self, feed: Feed) -> bool:
        now = self._clock()
        return now < feed.retry_at or now - feed.last_attempt < self.interval(feed, now)

    def _provider(self, role: str) -> ReadsbV2Provider | None:
        for feed in self.feeds:
            if feed.role == role and isinstance(feed.provider, ReadsbV2Provider):
                return feed.provider
        return None

    def live_aircraft(
        self, bbox: list[float], *, military: bool = False, hexes: list[str] | None = None
    ) -> dict[str, Any]:
        """Aircraft for one map view: the shared snapshot inside the monitored
        area, one direct request outside it. Raises :class:`ProviderError` when
        no feed can answer."""

        if self.covers(bbox):
            if not self._wait_for_data():
                raise ProviderError("no live feed answered")
            aircraft = self.snapshot()
            coverage: dict[str, Any] = {
                "mode": "monitored_area", "complete": True,
                "lat": self.lat, "lon": self.lon, "radius_nm": self.radius_nm,
            }
        else:
            aircraft, coverage = self._outside(bbox, military)
        now = self._clock()
        by_hex = {ac["hex"]: ac for ac in aircraft}
        chosen = [
            ac
            for ac in aircraft
            if in_bbox(ac.get("lat"), ac.get("lon"), bbox)
            and (not military or int(ac.get("dbFlags") or 0) & 1)
        ]
        shown = {ac["hex"] for ac in chosen}
        wanted = [h for h in (hexes or []) if h not in shown]
        for hex_id in wanted[:20]:
            if hex_id in by_hex:
                chosen.append({**by_hex[hex_id], "outside_view": True})
        for hex_id in [h for h in wanted if h not in by_hex][:MAX_EXTRA_HEXES]:
            chosen.extend({**ac, "outside_view": True} for ac in self._one(hex_id))
        chosen = [self._identified(ac) if ac["hex"] in (hexes or [])[:MAX_EXTRA_HEXES] else ac for ac in chosen]
        used = {name for ac in chosen for name in ac.get("sources", [])}
        return {
            "now": now * 1000,
            "aircraft": chosen,
            "coverage": coverage,
            "feeds": [feed.name for feed in self.feeds if feed.name in used],
        }

    def _outside(self, bbox: list[float], military: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        failure: ProviderError | None = None
        # A moving view asks often, so the metered backup answers at most once a
        # minute per view and never touches the lookup reserve.
        for role, options in (("primary", {}), ("backup", {"ttl": 60.0, "keep": LOOKUP_RESERVE})):
            provider = self._provider(role)
            if provider is None:
                continue
            try:
                result = provider.fetch_aircraft(
                    bbox, military=military, attempts=1, timeout=config.LIVE_TIMEOUT_S, **options
                )
            except ProviderError as exc:
                failure = exc
                logger.warning("ADS-B feed %s failed: %s", provider.name, " ".join(str(exc).split()))
                continue
            now_s = self._feed_time((result.get("now") or self._clock() * 1000) / 1000)
            others = [r for r in self.reports() if r.feed != provider.name]
            fused = fuse(
                [FeedReport(provider.name, now_s, result["aircraft"]), *others], self._clock(), max_age_s=LIVE_MAX_AGE_S
            )
            return fused, result["coverage"]
        raise failure or ProviderError("no live feed is configured")

    def _one(self, hex_id: str) -> list[dict[str, Any]]:
        """A selected aircraft that is in no current answer, asked for by address."""

        provider = self._provider("primary")
        if provider is None:
            return []
        try:
            found = provider.fetch_hex(hex_id, attempts=1, timeout=config.LIVE_TIMEOUT_S, ttl=10.0)
        except ProviderError as exc:
            logger.info("ADS-B feed %s has no answer for one aircraft: %s", provider.name, " ".join(str(exc).split()))
            return []
        now = self._clock()
        return fuse([FeedReport(provider.name, now, found)], now, max_age_s=float("inf"))

    def _identified(self, ac: dict[str, Any]) -> dict[str, Any]:
        """Fill a missing registration or type from hexdb.io, for selected aircraft only."""

        if ac.get("r") and ac.get("t"):
            return ac
        try:
            known = self.lookups.airframe(ac["hex"])
        except ProviderError:
            return ac
        if not known:
            return ac
        added = {key: value for key, value in known.items() if not ac.get(key)}
        return {**ac, **added, "identity_source": "hexdb.io"} if added else ac

    # ── recorder ─────────────────────────────────────────────────────────────
    @property
    def db_path(self) -> Path:
        path = self._db_path() if callable(self._db_path) else self._db_path
        if path is None:
            from .sink import db

            path = db.resolve_db_path(config.SKYWATCHER_DB or None)
        return Path(path)

    def start_recording(self) -> None:
        with self._record_guard:
            if self._recording_since is not None:
                return
            path = self.db_path
            lock = RecorderLock(path.with_name(path.name + ".recorder.lock"))
            try:
                if not lock.acquire():
                    raise RecorderError("Another Skywatcher window or poller is already recording to this database.")
                if self._sink_factory is None:
                    from .sink import RecorderSink

                    sink: _Sink = RecorderSink(path)
                else:
                    sink = self._sink_factory(path)
                sink.open()
            except (OSError, RuntimeError, sqlite3.Error) as exc:
                lock.release()
                if isinstance(exc, RecorderError):
                    refusal = exc
                else:
                    logger.error("ADS-B recorder could not open its database: %s", exc)
                    refusal = RecorderError("The recording database could not be opened; details are in the backend log.")
                # Kept for the Sources panel: an automatic start has nobody to answer to.
                self._recorder_error = str(refusal)
                raise refusal from None
            self._sink, self._recorder_lock = sink, lock
            self._last_points.clear()
            self._rows_written = 0
            self._recorder_error = None
            self._recorder_logged_at = float("-inf")
            for feed in self.feeds:
                feed.logged_up, feed.logged_at = None, float("-inf")
            self._recording_since = self._clock()
        self._ensure_running()

    def stop_recording(self) -> None:
        with self._record_guard:
            if self._sink is not None:
                try:
                    self._sink.note_state("recorder", True, self._clock())
                    self._sink.close()
                except (sqlite3.Error, RuntimeError) as exc:
                    logger.warning("ADS-B recorder did not close cleanly: %s", exc)
            if self._recorder_lock is not None:
                self._recorder_lock.release()
            self._sink = self._recorder_lock = self._recording_since = None

    def _record(self, feed: Feed, up: bool) -> None:
        with self._record_guard:
            sink = self._sink
            if sink is None:
                return
            now = self._clock()
            try:
                if feed.logged_up is not up or now - feed.logged_at >= LOG_EVERY_S:
                    sink.note_state(feed.name, up, now)
                    feed.logged_up, feed.logged_at = up, now
                if now - self._recorder_logged_at >= LOG_EVERY_S:
                    sink.note_state("recorder", True, now)
                    self._recorder_logged_at = now
                if not up:
                    return
                states, points = [], {}
                for ac in self.snapshot():
                    point = {
                        "t": now - ac["seen_pos"],
                        **{k: ac.get(k) for k in ("lat", "lon", "alt_baro", "baro_rate", "geom_rate", "track")},
                    }
                    if point["baro_rate"] is None:
                        point.pop("baro_rate")
                    if should_record(self._last_points.get(ac["hex"]), point):
                        states.append(readsb_to_state(ac, now, provider=ac["position_feed"], license_id=self._license(ac)))
                        points[ac["hex"]] = point
                self._rows_written += sink.write(states, now)
                self._last_points.update(points)  # only once they are stored
                self._recorder_error = None
            except (sqlite3.Error, RuntimeError) as exc:
                logger.error("ADS-B recorder write failed: %s", exc)
                self._recorder_error = "The last write failed; details are in the backend log."

    def _license(self, ac: dict[str, Any]) -> str:
        """Terms of every feed whose data is in this record."""

        terms = {feed.name: feed.provider.license for feed in self.feeds}
        return "; ".join(dict.fromkeys(terms[name] for name in ac["sources"] if terms.get(name)))

    # ── reporting ────────────────────────────────────────────────────────────
    def recorder_status(self) -> dict[str, Any]:
        path = self.db_path
        size = None
        with suppress(OSError):
            size = path.stat().st_size
            size += path.with_name(path.name + "-wal").stat().st_size
        return {
            "recording": self._recording_since is not None,
            "since": self._recording_since,
            "rows_written": self._rows_written,
            "error": self._recorder_error,
            "retention_days": config.RETENTION_DAYS,
            "database_bytes": size,
        }

    def feed_status(self) -> list[dict[str, Any]]:
        now = self._clock()
        with self._cond:
            recent = {
                feed.name: {ac["hex"] for ac in feed.report.aircraft}
                for feed in self.feeds
                if feed.report is not None and feed.last_success is not None and now - feed.last_success <= LIVE_MAX_AGE_S
            }
            rows = []
            for feed in self.feeds:
                provider, budget = feed.provider, feed.provider.budget
                others = set().union(*(seen for name, seen in recent.items() if name != feed.name))
                if feed.waiting:
                    state, reason = "waiting", "Paused until its request allowance or a requested pause ends."
                elif feed.failing_since is not None:
                    state, reason = "down", FEED_ERROR
                elif feed.last_success is not None:
                    state, reason = "up", None
                else:
                    state, reason = "idle", None
                compared = feed.name in recent and len(recent) > 1
                rows.append(
                    {
                        "id": feed.name,
                        "label": provider.label,
                        "role": feed.role,
                        "state": state,
                        "reason": reason,
                        "last_success": feed.last_success,
                        "interval_s": round(self.interval(feed, now)),
                        "retry_at": feed.retry_at if feed.waiting else None,
                        "aircraft": len(feed.report.aircraft) if feed.report and feed.name in recent else None,
                        "only_here": len(recent[feed.name] - others) if compared else None,
                        "allowance": {
                            "limit": budget.daily_limit,
                            "remaining": budget.remaining(),
                            "resets_at": budget.reset_at(),
                        },
                        "license": provider.license,
                        "attribution": provider.attribution,
                        "url": provider.home_url,
                        "redistributable": provider.redistributable,
                    }
                )
            return rows
