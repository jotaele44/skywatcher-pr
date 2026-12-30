"""NOAA vessel history: reader, store, import queue and API. Made-up vessels, no network."""

from __future__ import annotations

import io
import json
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest
import zstandard
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from server.backend import main, ocean_history_router
from skywatcher.ocean import marinecadastre
from skywatcher.ocean.history_jobs import HistoryJobs
from skywatcher.ocean.marinecadastre import (
    COLUMNS,
    ArchiveError,
    ArchiveIndex,
    ImportCancelled,
    read_day,
)
from skywatcher.ocean.store import OUTSIDE, OceanStore

DAY = date(2026, 9, 15)
SAN_JUAN = ("-66.10", "18.45")
SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "vessel_position.schema.json"


def row(mmsi="338000001", time="2026-09-15 00:00:00", lon=SAN_JUAN[0], lat=SAN_JUAN[1], **extra):
    values = dict.fromkeys(COLUMNS, "") | {
        "mmsi": mmsi, "base_date_time": time, "longitude": lon, "latitude": lat, "sog": "10.0", "cog": "90.0",
    } | extra
    return ",".join(values[name] for name in COLUMNS)


class Response(io.BytesIO):
    def __init__(self, body: bytes, size: int | None = None):
        super().__init__(body)
        self.headers = {"Content-Length": str(len(body) if size is None else size), "ETag": "0xSYNTHETIC"}


HEADER = ",".join(COLUMNS)


def file(*rows, header=HEADER):
    return zstandard.ZstdCompressor().compress(("\n".join([header, *rows]) + "\n").encode())


def read(*rows, **kwargs):
    return read_day(DAY, opener=lambda url: Response(file(*rows)), **kwargs)


# ── reader ──────────────────────────────────────────────────────────────────
def test_reader_keeps_the_area_and_one_position_per_vessel_per_five_minutes():
    result = read(
        row(time="2026-09-15 00:04:00"),
        row(time="2026-09-15 00:01:00", sog="1.0"),  # earlier, though later in the file
        row(time="2026-09-15 00:05:00"),
        row(mmsi="1000002", lon="-67.9", lat="18.2"),
        row(mmsi="338000009", lon="-120.0", lat="34.0"),
    )
    assert (result.raw_rows, result.area_rows, result.rejected_rows, result.vessels_in_area) == (5, 4, 0, 2)
    assert [(p["mmsi"], p["observed_at"][11:16]) for p in result.positions] == [
        ("001000002", "00:00"), ("338000001", "00:01"), ("338000001", "00:05"),
    ]
    assert result.url.endswith("/csv2/csv2026/ais-2026-09-15.csv.zst")


def test_reader_fills_vessel_details_from_any_row_and_drops_not_available_codes():
    result = read(
        row(heading="511", status="15", cog="360.0", sog="102.3", vessel_type="0"),
        row(time="2026-09-15 01:00:00", vessel_name='"SYNTHETIC, ONE"', imo="IMO9000001", vessel_type="70", length="180"),
    )
    first = result.positions[0]
    assert (first["vessel_name"], first["imo"], first["ship_type"], first["length_m"]) == ("SYNTHETIC, ONE", 9000001, 70, 180)
    assert [first[k] for k in ("heading_deg", "nav_status", "cog_deg", "sog_kn")] == [None] * 4
    validator = Draft202012Validator(json.loads(SCHEMA.read_text()))
    assert [e.message for p in result.positions for e in validator.iter_errors(p)] == []


def test_reader_counts_unusable_rows_without_failing():
    result = read(row(), row(mmsi="0"), row(time="2026-09-14 23:59:59"), row(time="nonsense"), "a,b,c", row(lat="north"), row() + ",extra")
    assert (result.rejected_rows, len(result.positions)) == (6, 1)


@pytest.mark.parametrize(
    ("body", "size", "message"),
    [
        (file(row(), header="mmsi,time,lat,lon"), None, "columns"),
        (b"not zstd at all", None, "damaged"),
        (file(row())[:-6], len(file(row())), "interrupted"),
        (b"", 10, "interrupted"),
    ],
)
def test_reader_refuses_a_changed_damaged_or_partial_file(body, size, message):
    with pytest.raises(ArchiveError, match=message):
        read_day(DAY, opener=lambda url: Response(body, size))


def test_reader_refuses_old_years_and_plain_http(monkeypatch):
    with pytest.raises(ArchiveError, match="2025"):
        read_day(date(2024, 1, 1))
    monkeypatch.setattr("skywatcher.ocean.config.MARINECADASTRE_BASE", "http://example.org")
    with pytest.raises(ArchiveError, match="https"):
        read_day(DAY)


def test_reader_stops_when_cancelled():
    with pytest.raises(ImportCancelled):
        read(row(), cancelled=lambda: True)


def test_index_lists_published_days_once_per_hour():
    calls, now = [], [0.0]
    listing = (
        "\ufeff<?xml version='1.0'?><EnumerationResults><Blobs>"
        "<Blob><Name>csv2/csv2026/ais-2026-09-15.csv.zst</Name><Properties><Content-Length>12</Content-Length></Properties></Blob>"
        "<Blob><Name>csv2/csv2026/index.html</Name><Properties><Content-Length>9</Content-Length></Properties></Blob>"
        "</Blobs></EnumerationResults>"
    )

    def opener(url):
        calls.append(url)
        return Response(listing.encode())

    index = ArchiveIndex(opener, lambda: now[0])
    assert index.days(2026) == index.days(2026) == {"2026-09-15": 12}
    assert len(calls) == 1
    now[0] = marinecadastre.LISTING_TTL_S + 1
    index.days(2026)
    assert len(calls) == 2
    with pytest.raises(ArchiveError):
        ArchiveIndex(lambda url: Response(b"<html"), lambda: 0.0).days(2026)


# ── store and queue ─────────────────────────────────────────────────────────
def corridor(lat, lon):
    return "sj" if lon > -66.5 else None


@pytest.fixture
def store(tmp_path):
    return OceanStore(tmp_path / "ocean.db")


def test_reimport_replaces_and_a_failure_keeps_the_old_day(store):
    rows = [row(), row(mmsi="338000002", lon="-67.0", lat="18.0")]
    outcomes = iter([rows, rows, ArchiveError("The download was interrupted."), RuntimeError("private detail"), [row()]])

    def reader(day, **kwargs):
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return read(*outcome, **kwargs)

    jobs = HistoryJobs(store, corridor, ["sj"], reader)
    seen = []
    for _ in range(5):
        jobs.request([DAY])
        jobs.join(10)
        status = store.imports()[0]
        seen.append((status["status"], status["message"], store.day(DAY)["kept_rows"], len(store.positions_at(DAY, 1440, 1440))))
    assert seen == [
        ("DONE", None, 2, 2),
        ("DONE", None, 2, 2),
        ("FAILED", "The download was interrupted.", 2, 2),
        ("FAILED", "The import failed; details are in the backend log.", 2, 2),
        ("DONE", None, 1, 1),
    ]
    assert {r["corridor_id"]: r["vessels"] for r in store.corridor_days()} == {"sj": 1, OUTSIDE: 0}


def test_cancel_stops_the_running_day_and_the_queue_and_retry_works(store, monkeypatch):
    monkeypatch.setattr("skywatcher.ocean.history_jobs._PROGRESS_EVERY_S", 0.0)
    started, go_on = threading.Event(), threading.Event()
    calls = []

    def reader(day, *, on_progress, cancelled):
        calls.append(day)
        if len(calls) == 1:
            started.set()
            assert go_on.wait(10)
            on_progress(5, 10)
            assert cancelled()
            raise ImportCancelled
        return read(row(), on_progress=on_progress, cancelled=cancelled)

    jobs = HistoryJobs(store, corridor, ["sj"], reader)
    jobs.request([DAY, DAY + timedelta(days=1)])
    assert started.wait(10)
    assert jobs.cancel() == 2
    go_on.set()
    jobs.join(10)
    assert (calls, [(r["day"], r["status"]) for r in store.imports()], store.days()) == ([DAY], [(DAY.isoformat(), "CANCELLED")], [])
    jobs.request([DAY])
    jobs.join(10)
    assert [d["day"] for d in store.days()] == [DAY.isoformat()]


def test_a_restart_marks_unfinished_days_and_downloads_nothing(store):
    with store.write() as conn:
        conn.executemany("INSERT INTO imports (day,status,requested_at,updated_at) VALUES (?,?,'t','t')",
                         [("2026-09-01", "RUNNING"), ("2026-09-02", "QUEUED"), ("2026-09-03", "DONE")])
    HistoryJobs(store, corridor, ["sj"], lambda *a, **k: pytest.fail("downloaded"))
    assert [r["status"] for r in store.imports()] == ["DONE", "INTERRUPTED", "INTERRUPTED"]


def test_a_full_disk_is_reported(store, monkeypatch):
    monkeypatch.setattr("skywatcher.ocean.config.MIN_FREE_BYTES", 1 << 62)
    jobs = HistoryJobs(store, corridor, ["sj"], lambda *a, **k: pytest.fail("downloaded"))
    jobs.request([DAY])
    jobs.join(10)
    assert (store.imports()[0]["status"], "disk space" in store.imports()[0]["message"]) == ("FAILED", True)


def test_positions_at_a_time_and_track_gaps(store):
    store.replace_day(read(
        row(time="2026-09-15 10:00:00"), row(time="2026-09-15 10:10:00", lon="-66.2"), row(time="2026-09-15 12:00:00", lon="-66.3"),
    ), corridor, ["sj"])
    at = lambda until, window: [p["lon"] for p in store.positions_at(DAY, until, window)]  # noqa: E731
    assert (at(610, 30), at(605, 30), at(700, 30), at(1440, 1440)) == ([-66.2], [-66.1], [], [-66.3])
    assert [p["new_leg"] for p in store.track("338000001", DAY, DAY)] == [True, False, True]


# ── API ─────────────────────────────────────────────────────────────────────
@pytest.fixture
def api(tmp_path, monkeypatch):
    path = tmp_path / "ocean.db"
    monkeypatch.setenv("SKYWATCHER_OCEAN_DB", str(path))
    monkeypatch.setattr(ocean_history_router, "_jobs", None)
    monkeypatch.setattr("skywatcher.ocean.marinecadastre._open", lambda url: pytest.fail("network"))
    # A private client address, which the write guard accepts without a token.
    return TestClient(main.app, client=("127.0.0.1", 1)), path


def load(days, api_path, rows=None):
    jobs = ocean_history_router.get_history_jobs()
    assert jobs.store.path == api_path
    for day in days:
        text = day.isoformat()
        body = file(*(rows or [row(time=f"{text} 01:00:00")]))
        jobs.store.replace_day(read_day(day, opener=lambda url, body=body: Response(body)), ocean_history_router._corridor_of,
                               [str(c["corridor_id"]) for c in ocean_history_router.DEFAULT_CORRIDORS])


def test_reads_do_not_create_the_database(api):
    client, path = api
    status = client.get("/api/ocean/history/status").json()
    assert (status["days"], status["imports"], status["storage_bytes"]) == ([], [], 0)
    assert client.get("/api/ocean/history/days/2026-09-15/vessels").status_code == 404
    assert client.get("/api/ocean/history/corridors?day=2026-09-15").status_code == 404
    assert client.get("/api/ocean/history/vessels/338000001/track?start=2026-09-15&end=2026-09-15").json()["count"] == 0
    answer = client.post("/api/ocean/history/imports/cancel")
    assert answer.status_code == 200
    answer = client.delete("/api/ocean/history/days/2026-09-15")
    assert answer.status_code == 404
    assert not path.exists()


def test_every_write_is_guarded(api, monkeypatch):
    client, path = api
    monkeypatch.setattr(main, "_WRITE_TOKEN", "synthetic")
    body = {"start": "2026-09-15", "end": "2026-09-15"}
    answer = client.post("/api/ocean/history/imports", json=body)
    assert answer.status_code == 401
    answer = client.post("/api/ocean/history/imports/cancel")
    assert answer.status_code == 401
    answer = client.delete("/api/ocean/history/days/2026-09-15")
    assert answer.status_code == 401
    assert not path.exists()
    routes = [r for r in ocean_history_router.router.routes if r.methods - {"GET", "HEAD"}]
    assert len(routes) == 3
    assert all(ocean_history_router.require_ocean_history_access in [d.dependency for d in r.dependencies] for r in routes)


@pytest.mark.parametrize(
    ("start", "end"),
    [("2026-09-02", "2026-09-01"), ("2024-12-31", "2025-01-01"), ("2026-08-01", "2026-09-01"), ("2199-01-01", "2199-01-01"), ("x", "y")],
)
def test_import_refuses_bad_ranges(api, start, end):
    client, path = api
    answer = client.post("/api/ocean/history/imports", json={"start": start, "end": end})
    assert answer.status_code == 422
    assert not path.exists()


def test_import_then_browse_then_remove(api, monkeypatch):
    client, path = api
    monkeypatch.setattr("skywatcher.ocean.history_jobs.read_day", None)
    jobs = ocean_history_router.get_history_jobs()
    jobs._reader = lambda day, **kwargs: read(row(vessel_name="SYNTHETIC ONE"), **kwargs)
    answer = client.post("/api/ocean/history/imports", json={"start": "2026-09-15", "end": "2026-09-15"})
    assert answer.status_code == 202
    jobs.join(10)
    status = client.get("/api/ocean/history/status").json()
    assert (status["imports"][0]["status"], status["days"][0]["vessels"]) == ("DONE", 1)
    answer = client.get("/api/ocean/history/days/2026-09-15/vessels?until=30&window=30").json()
    assert (answer["vessels"][0]["vessel_name"], answer["vessels"][0]["mode"]) == ("SYNTHETIC ONE", "archive")
    assert client.get("/api/ocean/history/vessels/338000001/track?start=2026-09-15&end=2026-10-16").status_code == 422
    answer = client.delete("/api/ocean/history/days/2026-09-15")
    assert answer.json()["days"] == []
    with jobs.store.read() as conn:
        assert [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("positions", "vessels", "corridor_days")] == [0, 0, 0]


def test_corridors_need_seven_other_days_before_calling_a_day_unusual(api):
    client, path = api
    busy = [row(mmsi=str(338000001 + n)) for n in range(3)]
    load([DAY], path, busy)
    load([DAY - timedelta(days=n) for n in range(1, 7)], path)
    get = lambda: client.get(f"/api/ocean/history/corridors?day={DAY}").json()  # noqa: E731
    first = get()
    san_juan = first["corridors"][0]
    assert (san_juan["corridor_id"], san_juan["vessels"], san_juan["average"], san_juan["outside_range"]) == ("sj_corridor", 3, 1.0, None)
    load([DAY - timedelta(days=7)], path)
    second = get()
    assert (first["baseline_days"], second["baseline_days"], second["corridors"][0]["outside_range"]) == (6, 7, "above")
    # A corridor nobody entered counts as zero, not as missing.
    assert (second["corridors"][2]["vessels"], second["corridors"][2]["average"]) == (0, 0.0)


def test_available_reports_a_failure_in_band(api, monkeypatch):
    client, _ = api

    def down(url):
        raise ArchiveError("The NOAA archive could not be reached.")

    monkeypatch.setattr(ocean_history_router, "_index", ArchiveIndex(down))
    body = client.get("/api/ocean/history/available?year=2026").json()
    assert (body["status"], body["reason"]) == (
        "upstream_unavailable", "NOAA's list of published days could not be loaded; details are in the backend log.",
    )


@pytest.mark.parametrize("year", ["2024", "2199", "x"])
def test_available_refuses_other_years(api, year):
    client, _ = api
    assert client.get(f"/api/ocean/history/available?year={year}").status_code == 422
    if year != "x":
        with pytest.raises(ArchiveError, match="this year"):
            ArchiveIndex(lambda url: pytest.fail("network")).days(int(year))
