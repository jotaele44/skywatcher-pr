"""API tests for /api/console/live/* with a fake provider (no network)."""

from datetime import date, datetime, timedelta, timezone

import pytest

pytest.importorskip("fastapi")
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from adsb.collector import RecorderError  # noqa: E402
from adsb.heatmap import decode_heatmap, encode_heatmap  # noqa: E402
from adsb.models import StateVector  # noqa: E402
from adsb.providers.adsblol import UpstreamNotFound  # noqa: E402
from adsb.providers.base import ProviderError  # noqa: E402
from adsb.sink import RecorderSink  # noqa: E402
from server.backend.console import live_router  # noqa: E402
from server.backend.main import app  # noqa: E402

LATEST = datetime(2026, 11, 3, 16, 0, tzinfo=timezone.utc)


class FakeProvider:
    site_base = "https://site.test"
    api_base = "https://api.test"

    def __init__(self, fail=False, error=None):
        self.fail = fail
        self.error = error or ProviderError("upstream down at https://internal.example/secret-path")
        self.calls = []

    def _maybe_fail(self):
        if self.fail:
            raise self.error

    def fetch_trace(self, hex_id, day=None):
        self.calls.append(("trace", hex_id, day))
        self._maybe_fail()
        return {"hex": hex_id, "points": [{"t": 1, "lat": 18, "lon": -66}], "upstream_url": "https://site.test/t"}

    def latest_complete_chunk_start(self):
        return LATEST

    def fetch_heatmap_chunk(self, moment):
        self.calls.append(("chunk", moment))
        self._maybe_fail()
        start = moment.replace(minute=(moment.minute // 30) * 30, second=0, microsecond=0).timestamp()
        slices = [
            {"timestamp": start + 10 * i, "interval_s": 10,
             "identities": [{"hex": "a37f12", "flight": "AAL1512", "squawk": "3037"}] if i == 0 else [],
             "positions": [{"hex": "a37f12", "lat": 18.4, "lon": -66.0 + i / 100, "alt_baro": 30000, "gs": 400.0, "source_type": "adsb_icao"},
                           {"hex": "c0ffee", "lat": 40.0, "lon": -73.0, "alt_baro": 1000, "gs": 100.0, "source_type": "mlat"}]}
            for i in range(180)
        ]
        return "globe_history/x/heatmap/32.bin.ttf", encode_heatmap(slices)

    def fetch_routes(self, planes):
        self._maybe_fail()
        return [{"callsign": planes[0]["callsign"]}]


class FakeLookups:
    def __init__(self, routes=None, fail=False):
        self.routes, self.fail, self.asked = routes or {}, fail, []

    def route(self, callsign, lat=None, lon=None):
        self.asked.append(callsign)
        if self.fail:
            raise ProviderError("adsbdb down at https://internal.example/secret-path")
        return self.routes.get(callsign)


class FakeCollector:
    lat, lon, radius_nm = 18.25, -66.65, 250.0

    def __init__(self, fail=False, lookups=None):
        self.fail = fail
        self.calls = []
        self.recording = False
        self.busy = False
        self.lookups = lookups or FakeLookups()

    def live_aircraft(self, bbox, *, military=False, hexes=None):
        self.calls.append((bbox, military, hexes))
        if self.fail:
            raise ProviderError("upstream down at https://internal.example/secret-path")
        return {"now": 1, "aircraft": [{"hex": "a37f12", "lat": 18.4, "lon": -66.0, "sources": ["adsbfi"]}],
                "coverage": {"mode": "point_radius", "complete": False}, "feeds": ["adsbfi"]}

    def feed_status(self):
        def row(name, label, license_id, redistributable):
            return {"id": name, "label": label, "role": "primary", "state": "up", "reason": None,
                    "last_success": 1_700_000_000.0, "interval_s": 5, "retry_at": None, "aircraft": 3, "only_here": 1,
                    "allowance": {"limit": 500, "remaining": 42, "resets_at": 1_700_003_600.0},
                    "license": license_id, "attribution": label, "url": f"https://{label}", "redistributable": redistributable}
        return [row("adsbfi", "adsb.fi", "personal", False), row("adsblol", "adsb.lol", "ODbL-1.0", True)]

    def recorder_status(self):
        return {"recording": self.recording, "since": 1_700_000_000.0 if self.recording else None, "rows_written": 7,
                "error": None, "retention_days": 30, "database_bytes": 4096}

    def start_recording(self):
        if self.busy:
            raise RecorderError("Another Skywatcher window or poller is already recording to this database.")
        self.recording = True

    def stop_recording(self):
        self.recording = False


@pytest.fixture
def client_with():
    def make(provider=None, collector=None):
        app.dependency_overrides[live_router.get_live_provider] = lambda: provider or FakeProvider()
        app.dependency_overrides[live_router.get_live_collector] = lambda: collector or FakeCollector()
        return TestClient(app, client=("127.0.0.1", 50000))

    yield make
    # Remove only our overrides: main.py wires other routes (e.g. the Sky Cameras
    # reviewer guard) through app.dependency_overrides too.
    app.dependency_overrides.pop(live_router.get_live_provider, None)
    app.dependency_overrides.pop(live_router.get_live_collector, None)


def test_status_reports_feeds_and_openaip_credentials(client_with, monkeypatch):
    monkeypatch.delenv("OPENAIP_API_KEY", raising=False)
    body = client_with(FakeProvider()).get("/api/console/live/status").json()
    feeds = {feed["id"]: feed for feed in body["feeds"]}
    assert set(feeds) == {"live.aircraft", "live.military", "adsblol.trace", "adsblol.replay", "live.routes", "openaip.tiles"}
    assert feeds["openaip.tiles"]["status"] == "missing_credentials"
    assert body["policy"]["bot_protected_endpoints_used"] is False
    monkeypatch.setenv("OPENAIP_API_KEY", "k")
    body = client_with(FakeProvider()).get("/api/console/live/status").json()
    assert body["openaip"]["configured"] is True


def test_aircraft_envelope_carries_provenance_and_coverage(client_with):
    collector = FakeCollector()
    response = client_with(collector=collector).get("/api/console/live/aircraft", params={"bbox": "-68.2,17.8,-65.1,18.7", "hex": "A37F12", "military": "true"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "available" and body["count"] == 1
    assert body["feed"] == "live.military"
    source = body["source"]
    assert source["license"] == "personal" and source["persisted"] is False and source["redistributable"] is False
    assert source["feeds"] == [{"id": "adsbfi", "label": "adsb.fi", "url": "https://adsb.fi",
                                "license": "personal", "attribution": "adsb.fi"}]
    assert "250 NM" in body["reason"]
    assert collector.calls[0] == ([-68.2, 17.8, -65.1, 18.7], True, ["a37f12"])


def test_aircraft_validation_and_upstream_failure(client_with):
    client = client_with(collector=FakeCollector(fail=True))
    assert client.get("/api/console/live/aircraft", params={"bbox": "1,2,3"}).status_code == 422
    assert client.get("/api/console/live/aircraft", params={"bbox": "-68,17,-65,18", "hex": "nothex"}).status_code == 422
    body = client.get("/api/console/live/aircraft", params={"bbox": "-68,17,-65,18"}).json()
    assert body["status"] == "upstream_unavailable" and body["aircraft"] == []
    assert body["reason"] == live_router.LIVE_REASON


def test_upstream_exception_text_never_reaches_clients(client_with):
    client = client_with(FakeProvider(fail=True), FakeCollector(fail=True, lookups=FakeLookups(fail=True)))
    responses = [
        client.get("/api/console/live/aircraft", params={"bbox": "-68,17,-65,18"}),
        client.get("/api/console/live/trace/a37f12"),
        client.get("/api/console/live/replay", params={"ts": "2026-11-03T09:00:00Z", "bbox": "-68,17,-65,18"}),
        client.post("/api/console/live/routes", json={"planes": [{"callsign": "AAL1512"}]}),
    ]
    for response in responses:
        assert response.status_code == 200
        assert "internal.example" not in response.text and "upstream down" not in response.text


def test_not_found_and_decode_errors_map_to_fixed_reasons(client_with):
    missing = client_with(FakeProvider(fail=True, error=UpstreamNotFound("HTTP 404 for https://x/secret")))
    replay = missing.get("/api/console/live/replay", params={"ts": "2026-11-03T09:00:00Z", "bbox": "-68,17,-65,18"}).json()
    assert replay["reason"] == "adsb.lol has no replay data for this time."
    trace = missing.get("/api/console/live/trace/a37f12").json()
    assert trace["reason"] == "adsb.lol has no trace for this aircraft on this day."

    class BrokenChunk(FakeProvider):
        def fetch_heatmap_chunk(self, moment):
            return "x", b"\x00" * 32

    broken = client_with(BrokenChunk()).get("/api/console/live/replay", params={"ts": "2026-11-03T09:00:00Z", "bbox": "-68,17,-65,18"}).json()
    assert broken["status"] == "upstream_unavailable" and broken["reason"] == live_router.DECODE_REASON


def test_trace_endpoint(client_with):
    provider = FakeProvider()
    client = client_with(provider)
    body = client.get("/api/console/live/trace/a37f12", params={"date": "2026-11-01"}).json()
    assert body["status"] == "available" and body["points"]
    assert provider.calls[-1] == ("trace", "a37f12", date(2026, 11, 1))
    assert client.get("/api/console/live/trace/a37f12", params={"date": "yesterday"}).status_code == 422
    assert client_with(FakeProvider(fail=True)).get("/api/console/live/trace/a37f12").json()["status"] == "upstream_unavailable"


def test_replay_returns_bbox_frames_from_requested_time(client_with):
    client = client_with(FakeProvider())
    response = client.get("/api/console/live/replay", params={"ts": "2026-11-03T09:32:05Z", "bbox": "-68.2,17.8,-65.1,18.7", "window_s": 60})
    body = response.json()
    assert body["status"] == "available" and body["clamped_to_latest"] is False
    assert body["chunk"]["index"] == 19
    assert body["fields"][:3] == ["hex", "lat", "lon"]
    times = [frame["t"] for frame in body["frames"]]
    requested = datetime(2026, 11, 3, 9, 32, 5, tzinfo=timezone.utc).timestamp()
    assert times[0] <= requested < times[1]
    assert times[-1] < requested + 60
    rows = body["frames"][0]["aircraft"]
    assert rows == [["a37f12", 18.4, rows[0][2], 30000, 400.0, "adsb_icao", "AAL1512", "3037"]]


def test_replay_clamps_future_times_and_validates(client_with):
    client = client_with(FakeProvider())
    future = (LATEST + timedelta(hours=2)).isoformat()
    body = client.get("/api/console/live/replay", params={"ts": future, "bbox": "-68.2,17.8,-65.1,18.7"}).json()
    assert body["clamped_to_latest"] is True and body["ts_utc"] == "2026-11-03T16:01:00Z"
    assert client.get("/api/console/live/replay", params={"ts": "2026-11-03T09:00:00", "bbox": "-68,17,-65,18"}).status_code == 422
    failed = client_with(FakeProvider(fail=True)).get("/api/console/live/replay", params={"ts": "2026-11-03T09:00:00Z", "bbox": "-68,17,-65,18"}).json()
    assert failed["status"] == "upstream_unavailable" and failed["frames"] == []


def _recorded(tmp_path, monkeypatch, *, start, minutes):
    """A recorder database that ran for ``minutes`` from ``start`` with one aircraft in it."""

    path = tmp_path / "recorded.db"
    sink = RecorderSink(path)
    sink.open()
    for t in range(start, start + minutes * 60 + 1, 30):
        sink.note_state("recorder", True, t)
        sink.write([StateVector(
            icao24="a37f12", callsign="AAL1512", origin_country="", time_position=t, last_contact=t,
            longitude=-66.0, latitude=18.4, baro_altitude=9144.0, on_ground=False, velocity=205.8, true_track=90.0,
            vertical_rate=0.0, geo_altitude=None, squawk="3037", position_source=0, sources=("adsbfi",), license="personal",
        )], t)
    sink.close()
    monkeypatch.setattr(live_router, "_recorder_db", lambda: path)
    return path


def test_replay_plays_the_recording_first_and_adsblol_where_nothing_was_recorded(client_with, tmp_path, monkeypatch):
    start = int(datetime(2026, 11, 3, 9, 10, tzinfo=timezone.utc).timestamp())
    _recorded(tmp_path, monkeypatch, start=start, minutes=10)
    provider = FakeProvider()
    client = client_with(provider)

    def play(minute, window_s=300):
        return client.get("/api/console/live/replay", params={"ts": f"2026-11-03T09:{minute:02d}:00Z", "bbox": "-68.2,17.8,-65.1,18.7", "window_s": window_s}).json()

    inside = play(12)
    assert inside["feed"] == "recording.replay" and provider.calls == []
    row = dict(zip(inside["fields"], inside["frames"][0]["aircraft"][0], strict=True))
    assert row["alt_baro"] == 30000 and row["gs"] == 400.0 and row["sources"] == ["adsbfi"]
    assert inside["thinning"]["one_in"] == 1
    # The answer ends where the recording ends ...
    assert play(18)["window"]["end_utc"] == "2026-11-03T09:20:00Z"
    # ... adsb.lol fills the time around it, and hands over when it starts.
    before = play(8)
    assert before["feed"] == "adsblol.replay" and before["window"]["end_utc"] == "2026-11-03T09:10:00Z"
    assert play(20)["feed"] == "adsblol.replay"


def test_recording_activity_tells_unrecorded_time_from_an_empty_sky(client_with, tmp_path, monkeypatch):
    start = int(datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc).timestamp())
    _recorded(tmp_path, monkeypatch, start=start, minutes=20)
    client = client_with(FakeProvider())
    body = client.get("/api/console/live/recording/activity", params={"start": "2026-11-03T04:00:00Z"}).json()
    assert body["status"] == "available" and len(body["buckets"]) == 96
    nine = body["buckets"][20]
    assert nine["positions"] == 30 and nine["aircraft"] == 1 and nine["recorded_s"] == 900
    assert body["buckets"][19]["recorded_s"] == 0 and body["stretches"] == [[start, start + 1200]]
    assert client.get("/api/console/live/recording/activity", params={"start": "yesterday"}).status_code == 422


def test_an_unreadable_recording_is_reported_not_hidden(client_with, tmp_path, monkeypatch):
    broken = tmp_path / "broken.db"
    broken.write_bytes(b"not a database, but long enough to be opened as one" * 40)
    monkeypatch.setattr(live_router, "_recorder_db", lambda: broken)
    client = client_with(FakeProvider())
    activity = client.get("/api/console/live/recording/activity", params={"start": "2026-11-03T04:00:00Z"}).json()
    assert activity["status"] == "unavailable" and "could not be read" in activity["reason"]
    replay = client.get("/api/console/live/replay", params={"ts": "2026-11-03T09:12:00Z", "bbox": "-68.2,17.8,-65.1,18.7"}).json()
    assert replay["feed"] == "adsblol.replay" and "could not be read" in replay["recording_error"]


def test_routes_endpoint(client_with):
    client = client_with(FakeProvider())
    assert client.post("/api/console/live/routes", json={"planes": "x"}).status_code == 422
    assert client.post("/api/console/live/routes", json={"planes": ["x"]}).status_code == 422
    body = client.post("/api/console/live/routes", json={"planes": [{"callsign": "AAL1512"}]}).json()
    assert body["status"] == "available" and [r["callsign"] for r in body["routes"]] == ["AAL1512"]
    assert body["routes"][0]["source"] == "adsb.lol"
    assert client.post("/api/console/live/routes", json={"planes": [{"callsign": "A", "lat": "x"}]}).status_code == 422


def test_routes_ask_adsbdb_first_and_adsblol_for_the_rest(client_with):
    class Lol(FakeProvider):
        def fetch_routes(self, planes):
            self.calls.append([p["callsign"] for p in planes])
            self._maybe_fail()
            return [{"callsign": "FAR1", "route": "SJU - STT", "plausible": True}]

    known = {"AAL1": {"callsign": "AAL1", "route": "SJU - MIA", "plausible": True, "source": "adsbdb"},
             "FAR1": {"callsign": "FAR1", "route": "?? GEO - MIA", "plausible": False, "source": "adsbdb"}}
    planes = {"planes": [{"callsign": "AAL1"}, {"callsign": "FAR1"}, {"callsign": "NEW1"}]}
    lol = Lol()
    body = client_with(lol, FakeCollector(lookups=FakeLookups(known))).post("/api/console/live/routes", json=planes).json()
    routes = {r["callsign"]: r for r in body["routes"]}
    assert lol.calls == [["FAR1", "NEW1"]]
    assert routes["AAL1"]["route"] == "SJU - MIA" and routes["FAR1"]["route"] == "SJU - STT" and "NEW1" not in routes
    # One service down: what the other knows is still shown.
    partial = client_with(Lol(fail=True), FakeCollector(lookups=FakeLookups(known))).post("/api/console/live/routes", json=planes).json()
    assert partial["status"] == "available" and {r["callsign"] for r in partial["routes"]} == {"AAL1", "FAR1"}
    # adsbdb down: it is asked once, not once per callsign.
    lookups = FakeLookups(fail=True)
    client_with(Lol(), FakeCollector(lookups=lookups)).post("/api/console/live/routes", json=planes)
    assert lookups.asked == ["AAL1"]


def test_sources_report_health_allowance_and_recorder(client_with):
    body = client_with().get("/api/console/live/sources").json()
    first = body["sources"][0]
    assert first["id"] == "adsbfi" and first["last_success_utc"] == "2023-11-14T22:13:20Z"
    assert first["allowance"] == {"limit": 500, "remaining": 42, "resets_at_utc": "2023-11-14T23:13:20Z"}
    assert body["recorder"]["recording"] is False and body["recorder"]["since_utc"] is None
    assert "may still be there" in body["note"]


def test_recorder_start_and_stop(client_with):
    collector = FakeCollector()
    client = client_with(collector=collector)
    assert client.post("/api/console/live/recorder/start").json()["recorder"]["recording"] is True
    assert client.post("/api/console/live/recorder/stop").json()["recorder"]["recording"] is False
    collector.busy = True
    refused = client.post("/api/console/live/recorder/start")
    assert refused.status_code == 409 and "already recording" in refused.json()["detail"]


def test_recorder_needs_the_write_guard(client_with):
    collector = FakeCollector()
    client_with(collector=collector)
    outside = TestClient(app, client=("203.0.113.9", 50000))
    for action in ("start", "stop"):
        assert outside.post(f"/api/console/live/recorder/{action}").status_code == 403
    assert collector.recording is False
    # A router mounted without the binding refuses instead of allowing.
    with pytest.raises(HTTPException) as caught:
        live_router.require_recorder_access()
    assert caught.value.status_code == 503


def test_the_backend_starts_recording_only_when_configured(monkeypatch):
    collector = FakeCollector()
    monkeypatch.setattr(live_router, "get_live_collector", lambda: collector)
    monkeypatch.delenv("PRII_ACCESS_MODE", raising=False)
    monkeypatch.delenv("ADSB_COLLECTOR_AUTOSTART", raising=False)
    with TestClient(app):
        assert collector.recording is False
    monkeypatch.setenv("ADSB_COLLECTOR_AUTOSTART", "1")
    with TestClient(app):
        assert collector.recording is True
    collector.recording, collector.busy = False, True
    with TestClient(app) as client:  # another recorder holds the database: the app still starts
        assert client.get("/health").status_code == 200


def test_openaip_tile_requires_key_and_valid_coordinates(client_with, monkeypatch):
    client = client_with(FakeProvider())
    monkeypatch.delenv("OPENAIP_API_KEY", raising=False)
    assert client.get("/api/console/live/tiles/openaip/3/9/9.png").status_code == 422
    assert client.get("/api/console/live/tiles/openaip/3/-1/2.png").status_code == 422
    assert client.get("/api/console/live/tiles/openaip/3/%2E%2E/2.png").status_code == 422
    assert client.get("/api/console/live/tiles/openaip/3/1/1.png").status_code == 503
    monkeypatch.setenv("OPENAIP_API_KEY", "secret")
    captured = {}

    def fake_fetch(url, key):
        captured["url"], captured["key"] = url, key
        return b"\x89PNG"

    monkeypatch.setattr(live_router, "_fetch_openaip_tile", fake_fetch)
    response = client.get("/api/console/live/tiles/openaip/3/1/2.png")
    assert response.status_code == 200 and response.content == b"\x89PNG"
    assert captured == {"url": "https://api.tiles.openaip.net/api/data/openaip/3/1/2.png", "key": "secret"}
    assert "secret" not in response.headers.get("cache-control", "")

    def failing_fetch(url, key):
        raise OSError("connect to 10.0.0.5 refused")

    monkeypatch.setattr(live_router, "_fetch_openaip_tile", failing_fetch)
    failed = client.get("/api/console/live/tiles/openaip/3/1/2.png")
    assert failed.status_code == 502 and "10.0.0.5" not in failed.text


def test_replay_decoder_sanity_for_fake_chunk():
    _, data = FakeProvider().fetch_heatmap_chunk(datetime(2026, 11, 3, 9, 32, tzinfo=timezone.utc))
    assert len(decode_heatmap(data).slices) == 180


def test_log_safe_keeps_log_entries_on_one_line():
    assert live_router._log_safe(ValueError("a\r\nforged: entry\nb")) == "a  forged: entry b"
