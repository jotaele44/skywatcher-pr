"""Collector: shared polling, failover, thinning, recording. No network, no waiting."""

import sqlite3
import threading
from datetime import datetime, timezone

import pytest

from adsb import collector as mod
from adsb import config
from adsb.collector import Collector, Feed, RecorderError, RecorderLock, should_record
from adsb.providers.base import AdsbProvider, ProviderError
from adsb.providers.budget import RequestBudget
from adsb.providers.readsb_v2 import ReadsbV2Provider

PR = [-67.5, 17.8, -65.5, 18.7]
MIAMI = [-81.0, 25.0, -80.0, 26.0]


class Clock:
    def __init__(self):
        self.now = 1_700_000_000.0
        self.lock = threading.Lock()

    def __call__(self):
        return self.now


class FakeFeed(ReadsbV2Provider):
    redistributable = False

    def __init__(self, name, clock, daily_limit=None, aircraft=None):
        self.name = self.label = self.attribution = name
        self.license = f"{name} terms"
        self.home_url = f"https://{name}.test"
        super().__init__(api_base="https://x.test", clock=clock,
                         budget=RequestBudget(name, daily_limit=daily_limit, clock=clock))
        self.aircraft = aircraft if aircraft is not None else [
            {"hex": "a1b2c3", "lat": 18.2, "lon": -66.4, "seen_pos": 1, "alt_baro": 30000, "track": 90}
        ]
        self.down = False
        self.polls = 0
        self.direct = []

    def fetch_area(self, bbox, *, keep=0):
        self.budget.acquire(keep=keep)
        self.polls += 1
        if self.down:
            raise ProviderError("down")
        return {"now_s": self._clock(), "aircraft": [dict(ac) for ac in self.aircraft]}

    def fetch_aircraft(self, bbox, *, military=False, hexes=None, **request):
        self.direct.append(bbox)
        if self.down:
            raise ProviderError("down")
        return {"now": self._clock() * 1000, "aircraft": [
            {"hex": "c0ffee", "lat": 25.5, "lon": -80.5, "seen_pos": 1}], "coverage": {"mode": "point_radius", "complete": True}}

    def fetch_hex(self, hex_id, **request):
        return []


class NoLookups:
    def airframe(self, hex_id):
        return {"r": "N1TEST", "t": "C172"} if hex_id == "a1b2c3" else None


def _setup(tmp_path, **kwargs):
    clock = Clock()
    fi, sky, lol = FakeFeed("adsbfi", clock), FakeFeed("opensky", clock), FakeFeed("adsblol", clock, daily_limit=500)
    feeds = [Feed(fi, "primary"), Feed(sky, "secondary"), Feed(lol, "backup")]
    collector = Collector(feeds, clock=clock, db_path=tmp_path / "s.db", lookups=NoLookups(),
                          area=(18.25, -66.65, 250.0), **kwargs)
    collector._ensure_running = lambda: None  # tests drive the polls themselves
    return collector, clock, fi, sky, lol


def _run(collector, clock, seconds, step=5):
    for _ in range(int(seconds / step)):
        for feed in collector.due(clock.now):
            collector.poll(feed)
        clock.now += step


def test_a_full_day_stays_inside_every_allowance(tmp_path):
    collector, clock, fi, sky, lol = _setup(tmp_path)
    collector._recording_since = clock.now
    _run(collector, clock, 86_400)
    assert lol.polls == 288 and sky.polls == 144  # OpenSky: 2 credits each, 288 of 400
    assert fi.polls == 17_280


def test_a_day_long_outage_of_the_primary_never_exhausts_the_backup(tmp_path):
    collector, clock, fi, sky, lol = _setup(tmp_path)
    collector._recording_since = clock.now
    fi.down = sky.down = True
    longest, last, seen = 0.0, clock.now, 0
    for _ in range(int(86_000 / 5)):
        _run(collector, clock, 5)
        if lol.polls != seen:
            longest, last, seen = max(longest, clock.now - last), clock.now, lol.polls
    assert lol.polls <= 400  # 100 of the 500 stay free for lookups
    assert longest < 900  # and there is no hole in the day


def test_an_outage_late_in_the_day_uses_the_lookup_reserve(tmp_path):
    collector, clock, fi, sky, lol = _setup(tmp_path)
    collector._recording_since = clock.now
    lol.budget.acquire(cost=403)  # 97 left
    _run(collector, clock, 600)
    assert lol.polls == 0  # the main feed works: the rest is for lookups
    fi.down = sky.down = True
    _run(collector, clock, 6 * 3600)
    assert 20 <= lol.polls <= 87  # paced over the day, and never the last ten


def test_nothing_is_polled_when_nobody_looks_or_records(tmp_path):
    collector, clock, fi, *_ = _setup(tmp_path)
    assert collector.due(clock.now) == []
    collector._demand_at = clock.now
    _run(collector, clock, 30)
    assert fi.polls == 6
    _run(collector, clock, 600)
    assert fi.polls == 12  # stopped a minute after the last request


def test_many_tabs_share_one_snapshot(tmp_path):
    collector, clock, fi, *_ = _setup(tmp_path)
    collector._demand_at = clock.now
    _run(collector, clock, 5)
    polls = fi.polls
    for _ in range(20):
        result = collector.live_aircraft(PR)
    assert fi.polls == polls and not fi.direct
    (ac,) = result["aircraft"]
    assert ac["hex"] == "a1b2c3" and set(ac["sources"]) == {"adsbfi", "opensky", "adsblol"}
    assert result["feeds"] == ["adsbfi", "opensky", "adsblol"]


def test_a_view_outside_the_area_asks_the_primary_then_the_backup(tmp_path):
    collector, clock, fi, _sky, lol = _setup(tmp_path)
    assert [ac["hex"] for ac in collector.live_aircraft(MIAMI)["aircraft"]] == ["c0ffee"]
    assert len(fi.direct) == 1 and not lol.direct
    fi.down = True
    assert collector.live_aircraft(MIAMI)["feeds"] == ["adsblol"]
    lol.down = True
    with pytest.raises(ProviderError):
        collector.live_aircraft(MIAMI)


def test_the_first_view_fails_quickly_when_every_feed_is_down(tmp_path):
    collector, clock, *feeds = _setup(tmp_path)
    for feed in feeds:
        feed.down = True

    def poll_all():
        for feed in collector.feeds:
            collector.poll(feed)

    collector._ensure_running = poll_all
    with pytest.raises(ProviderError):
        collector.live_aircraft(PR)


def test_selected_and_military_aircraft(tmp_path):
    collector, clock, fi, *_ = _setup(tmp_path)
    fi.aircraft.append({"hex": "ae0001", "lat": 21.0, "lon": -66.0, "seen_pos": 1, "dbFlags": 1, "r": "1", "t": "C17"})
    collector._demand_at = clock.now
    _run(collector, clock, 5)
    result = collector.live_aircraft(PR, hexes=["ae0001", "a1b2c3"])
    by_hex = {ac["hex"]: ac for ac in result["aircraft"]}
    assert by_hex["ae0001"]["outside_view"] is True
    assert by_hex["a1b2c3"]["r"] == "N1TEST" and by_hex["a1b2c3"]["identity_source"] == "hexdb.io"
    assert collector.live_aircraft(PR, military=True)["aircraft"] == []


def test_a_wrong_computer_clock_does_not_empty_the_map(tmp_path):
    collector, clock, fi, *_ = _setup(tmp_path)
    fi._clock = lambda: clock.now + 600  # the feed's clock is right, ours is 10 min slow
    collector._demand_at = clock.now
    _run(collector, clock, 5)
    assert len(collector.snapshot()) == 1


def test_status_counts_what_only_one_feed_saw(tmp_path):
    collector, clock, fi, sky, lol = _setup(tmp_path)
    fi.aircraft.append({"hex": "abcdef", "lat": 18.0, "lon": -66.0, "seen_pos": 1})
    lol.down = True
    collector._demand_at = clock.now
    _run(collector, clock, 5)
    rows = {row["id"]: row for row in collector.feed_status()}
    assert rows["adsbfi"]["only_here"] == 1 and rows["opensky"]["only_here"] == 0
    assert rows["adsblol"]["state"] == "down" and rows["adsblol"]["aircraft"] is None


# ── thinning ─────────────────────────────────────────────────────────────────
def _point(t, **extra):
    return {"t": t, "lat": 18.2, "lon": -66.4, "alt_baro": 30000, "track": 90, "baro_rate": 0, **extra}


@pytest.mark.parametrize(("current", "stored"), [
    (_point(20), False),  # steady cruise
    (_point(30), True),
    (_point(10, track=101), True),  # turning
    (_point(10, track=95), False),
    (_point(10, baro_rate=-900), True),  # descending
    (_point(10, alt_baro=8000), True),  # low
    (_point(5, alt_baro=8000), False),
    (_point(1, alt_baro="ground"), True),  # landing
    (_point(0), False),  # the same report again
    (_point(-5), False),  # an older one
])
def test_thinning_in_flight(current, stored):
    assert should_record(_point(0), current) is stored


def test_thinning_on_the_ground():
    parked = _point(0, alt_baro="ground")
    assert should_record(None, parked)
    assert not should_record(parked, _point(600, alt_baro="ground"))
    assert should_record(parked, _point(900, alt_baro="ground"))
    assert should_record(parked, _point(20, alt_baro="ground", lat=18.21))


def test_track_differences_wrap_at_north():
    assert not should_record(_point(0, track=358), _point(10, track=3))


# ── recording ────────────────────────────────────────────────────────────────
def _query(path, sql):
    with sqlite3.connect(path) as conn:
        return conn.execute(sql).fetchall()


def test_recording_writes_provenance_and_when_each_feed_was_up(tmp_path):
    collector, clock, fi, _sky, _lol = _setup(tmp_path)
    collector.start_recording()
    collector.start_recording()  # pressing start twice is harmless
    _run(collector, clock, 65)
    fi.down = True
    _run(collector, clock, 120)
    collector.stop_recording()
    db = tmp_path / "s.db"
    rows = _query(db, "SELECT icao24, sources, license, time_position FROM adsb_state_vectors ORDER BY time_position")
    assert len(rows) >= 2 and rows[0][0] == "a1b2c3"
    assert rows[0][1] == "adsbfi" and rows[0][2] == "adsbfi terms"
    log = _query(db, "SELECT state, started_at, ended_at FROM adsb_collection_log WHERE source = 'adsbfi' ORDER BY id")
    assert [state for state, *_ in log] == ["up", "down"]
    assert log[1][2] > log[1][1]
    assert _query(db, "SELECT state FROM adsb_collection_log WHERE source = 'recorder'") == [("up",)]
    assert _query(db, "SELECT COUNT(*), MIN(status) FROM ingestion_batches") == [(1, "completed")]
    assert collector.recorder_status()["recording"] is False


def test_only_one_recorder_per_database(tmp_path):
    first, *_ = _setup(tmp_path)
    second, *_ = _setup(tmp_path)
    first.start_recording()
    with pytest.raises(RecorderError):
        second.start_recording()
    status = second.recorder_status()
    assert status["recording"] is False and "already recording" in status["error"]
    first.stop_recording()
    second.start_recording()
    assert second.recorder_status()["error"] is None
    second.stop_recording()


def test_the_lock_is_released_when_the_database_cannot_be_opened(tmp_path):
    class Broken:
        def __init__(self, path):
            pass

        def open(self):
            raise sqlite3.OperationalError("disk I/O error at /secret/path")

    collector, *_ = _setup(tmp_path, sink_factory=Broken)
    with pytest.raises(RecorderError) as caught:
        collector.start_recording()
    assert "/secret/path" not in str(caught.value)
    assert collector.recorder_status()["error"] == str(caught.value)
    lock = RecorderLock(tmp_path / "s.db.recorder.lock")
    assert lock.acquire()
    lock.release()


def test_a_failed_write_is_reported_and_retried(tmp_path):
    collector, clock, *_ = _setup(tmp_path)
    collector.start_recording()
    real = collector._sink.write
    calls = []

    def flaky(states, now):
        calls.append(len(states))
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(states, now)

    collector._sink.write = flaky
    collector.poll(collector.feeds[0])
    assert collector.recorder_status()["error"]
    collector.poll(collector.feeds[0])
    assert calls == [1, 1]  # the same position is offered again, not lost
    assert collector.recorder_status()["error"] is None and collector.recorder_status()["rows_written"] == 1
    collector.stop_recording()


@pytest.mark.parametrize(("mode", "choice", "expected"), [
    ("", "", False), ("", "1", True), ("operator", "", True), ("operator", "0", False), ("guest", "", False), ("guest", "1", False),
])
def test_autostart_is_for_operators_or_on_request(monkeypatch, mode, choice, expected):
    monkeypatch.setenv("PRII_ACCESS_MODE", mode)
    monkeypatch.setenv("ADSB_COLLECTOR_AUTOSTART", choice)
    assert config.recorder_autostart() is expected


def test_the_background_thread_polls_and_stops(tmp_path):
    clock_start = datetime.now(timezone.utc).timestamp()
    feed = FakeFeed("adsbfi", lambda: datetime.now(timezone.utc).timestamp())
    collector = Collector([Feed(feed, "primary")], db_path=tmp_path / "s.db", lookups=NoLookups(), area=(18.25, -66.65, 250.0))
    try:
        assert len(collector.live_aircraft(PR)["aircraft"]) == 1
        assert feed.polls >= 1 and clock_start
    finally:
        collector.shutdown()
    assert not collector._thread.is_alive()


def test_every_configured_feed_is_an_adsb_provider_with_terms():
    for feed in mod.default_feeds():
        assert isinstance(feed.provider, AdsbProvider)
        assert feed.provider.license and feed.provider.attribution and feed.provider.home_url.startswith("https://")
