"""Gate: imported track files persist immutably and link to the corpus as candidates only."""

from __future__ import annotations

import hashlib

import pytest

import skywatcher.fr24.database as db
import skywatcher.fr24.database_migrations as migrations
from skywatcher.fpim.track_files import parse_track_file
from skywatcher.fr24 import track_imports as ti
from skywatcher.fr24.flight_corpus import persist_corpus_snapshot

TRACK_TABLES = {
    "imported_track_sources",
    "imported_track_source_blobs",
    "imported_tracks",
    "imported_track_points",
    "imported_track_corpus_candidates",
}

TIMED_CSV = (
    b"Timestamp,UTC,Callsign,Position,Altitude,Speed,Direction\n"
    b'1766761782,2025-12-26T15:09:42Z,N540DB,"18.338324,-65.651604",250,35,333\n'
    b'1766761842,2025-12-26T15:10:42Z,N540DB,"18.339,-65.652",300,36,334\n'
)
UNTIMED_KML = (
    b'<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>N1/N540DB</name>'
    b"<Placemark><LineString><coordinates>-66.1,18.1 -66.2,18.2</coordinates></LineString></Placemark>"
    b"</Document></kml>"
)


def _store(dbp, data: bytes, name: str, **kwargs) -> ti.TrackImportResult:
    parsed = parse_track_file(data, name)
    assert parsed.ready, parsed
    return ti.persist_track_import(dbp, source_bytes=data, filename=name, parsed=parsed, **kwargs)


def _corpus_record(uid: str, *, callsign: str, start: str, end: str, manifestations=()) -> dict:
    return {
        "corpusUid": uid,
        "monthBucket": start[:7],
        "sourceFlightIdRaw": uid,
        "callsignRaw": callsign,
        "pointCount": 2,
        "startTimeUtc": start,
        "endTimeUtc": end,
        "start": {"lat": 18.3, "lon": -65.6},
        "end": {"lat": 18.4, "lon": -65.7},
        "sourceManifestations": list(manifestations),
        "raw": {"uid": uid},
    }


def _snapshot(dbp, records, *, source: bytes = b"snapshot-1"):
    return persist_corpus_snapshot(
        dbp,
        source_bytes=source,
        source_kind="master_flight_log_html",
        format_name="master-flight-log-backup",
        records=records,
    )


def _corpus_fingerprint(dbp) -> list:
    conn = db.connect(dbp, readonly=True)
    try:
        return [
            [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1")]
            for table in ("flight_corpus_records", "flight_source_manifestations", "flight_corpus_snapshots")
        ]
    finally:
        conn.close()


# ─── Migration ────────────────────────────────────────────────────────────────


def test_migration_0004_creates_track_tables(tmp_path):
    dbp = tmp_path / "s.db"
    result = migrations.initialize_database(dbp)
    assert 4 in result.applied
    conn = db.connect(dbp, readonly=True)
    try:
        assert TRACK_TABLES.issubset(set(db.list_tables(conn)))
    finally:
        conn.close()


def test_upgrade_from_0003_applies_only_later_migrations(tmp_path):
    dbp = tmp_path / "s.db"
    conn = db.connect(dbp)
    try:
        assert migrations.apply_migrations(conn, target=3) == [1, 2, 3]
        assert TRACK_TABLES.isdisjoint(set(db.list_tables(conn)))
    finally:
        conn.close()
    upgraded = migrations.initialize_database(dbp)
    assert upgraded.applied == [4, 5]
    assert upgraded.ok


# ─── Persistence ──────────────────────────────────────────────────────────────


def test_persist_is_idempotent_by_sha_and_keeps_exact_bytes(tmp_path):
    dbp = tmp_path / "s.db"
    first = _store(dbp, TIMED_CSV, "flight.csv", ingested_at="2026-12-22T00:00:00Z")
    assert not first.duplicate
    assert (first.track_count, first.point_count) == (1, 2)
    assert first.source_sha256 == hashlib.sha256(TIMED_CSV).hexdigest()

    again = _store(dbp, TIMED_CSV, "renamed.csv")
    assert again.duplicate
    assert again.import_id == first.import_id
    assert len(ti.list_track_imports(dbp)) == 1

    source = ti.read_source_bytes(dbp, first.import_id)
    assert source is not None
    assert source["bytes"] == TIMED_CSV
    assert source["filename"] == "flight.csv"


def test_read_back_preserves_raw_values_and_provenance(tmp_path):
    dbp = tmp_path / "s.db"
    stored = _store(dbp, TIMED_CSV, "dir/flight.csv")
    detail = ti.read_track_import(dbp, stored.import_id)
    assert detail is not None
    record = detail["import"]
    assert record["source_filename"] == "flight.csv"
    assert record["format"] == "csv"
    assert record["manifestation"] == "FR24_POSITION"
    assert record["crs"] == "EPSG:4326"
    assert record["crs_basis"] == "assumed_decimal_degrees"
    assert record["parser_version"].startswith("fpim-track-files/")
    assert record["diagnostics"]["accepted_points"] == 2
    track = detail["tracks"][0]
    assert track["callsign_raw"] == "N540DB"
    assert track["time_basis"] == "timestamped"
    assert track["first_time_utc"] == "2025-12-26T15:09:42.000Z"
    assert track["identity_values"] == {"callsign": ["N540DB"]}
    assert track["candidates"] == []
    assert track["candidate_status"] == "none"


def test_feature_collection_is_lon_lat_linestrings(tmp_path):
    dbp = tmp_path / "s.db"
    stored = _store(dbp, TIMED_CSV, "flight.csv")
    collection = ti.import_feature_collection(dbp, stored.import_id)
    assert collection["truncated"] is False
    feature = collection["features"][0]
    assert feature["geometry"] == {
        "type": "LineString",
        "coordinates": [[-65.651604, 18.338324], [-65.652, 18.339]],
    }
    assert feature["properties"]["time_basis"] == "timestamped"
    assert feature["properties"]["candidate_status"] == "none"


def _long_csv(points: int) -> bytes:
    rows = ["UTC,Latitude,Longitude"]
    rows += [
        f"2026-01-01T{i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}Z,{18 + i * 1e-5:.5f},{-66 + i * 1e-5:.5f}"
        for i in range(points)
    ]
    return ("\n".join(rows) + "\n").encode()


def test_track_point_share_is_the_largest_even_share_that_fits():
    assert ti._track_point_share([5, 5], budget=50, cap=40) == 40
    # min(5, s) + 2 * min(100, s) <= 50  ->  s = 22
    assert ti._track_point_share([5, 100, 100], budget=50, cap=40) == 22
    assert ti._track_point_share([3] * 30, budget=50, cap=40) == 0


def test_map_layer_thins_a_big_track_and_still_draws_every_track(tmp_path):
    dbp = tmp_path / "s.db"
    _store(dbp, UNTIMED_KML, "small.kml")
    _store(dbp, _long_csv(50), "big.csv")
    collection = ti.import_feature_collection(dbp, max_points=20, max_track_points=10)
    assert collection["truncated"] is False and collection["omitted_track_count"] == 0
    big, small = collection["features"]  # newest import first
    assert big["properties"]["point_count"] == 50
    assert big["properties"]["simplified"] is True
    assert big["properties"]["rendered_point_count"] == len(big["geometry"]["coordinates"]) == 10
    full = ti.import_feature_collection(dbp, max_points=None, max_track_points=None)["features"][0]
    assert len(full["geometry"]["coordinates"]) == 50
    # Thinning keeps the first and last points and keeps their order.
    assert big["geometry"]["coordinates"][0] == full["geometry"]["coordinates"][0]
    assert big["geometry"]["coordinates"][-1] == full["geometry"]["coordinates"][-1]
    assert big["geometry"]["coordinates"] == [c for c in full["geometry"]["coordinates"]
                                               if c in big["geometry"]["coordinates"]]
    assert small["properties"]["simplified"] is False
    assert small["properties"]["rendered_point_count"] == 2


def test_only_a_budget_too_small_for_two_points_per_track_omits_tracks(tmp_path):
    dbp = tmp_path / "s.db"
    _store(dbp, TIMED_CSV, "a.csv")
    _store(dbp, UNTIMED_KML, "b.kml")
    collection = ti.import_feature_collection(dbp, max_points=3)
    assert collection["truncated"] is True
    assert collection["omitted_track_count"] == 1
    (feature,) = collection["features"]
    assert feature["properties"]["source_filename"] == "b.kml"  # the newest import is kept


def test_not_ready_parse_is_refused(tmp_path):
    parsed = parse_track_file(b"name,value\na,1\n", "x.csv")
    with pytest.raises(ti.TrackImportError):
        ti.persist_track_import(tmp_path / "s.db", source_bytes=b"name,value\na,1\n", filename="x.csv", parsed=parsed)


def test_readers_do_not_create_a_missing_database(tmp_path):
    dbp = tmp_path / "absent.db"
    assert ti.list_track_imports(dbp) == []
    assert ti.read_track_import(dbp, 1) is None
    assert ti.read_source_bytes(dbp, 1) is None
    assert ti.import_feature_collection(dbp)["features"] == []
    assert ti.refresh_corpus_candidates(dbp) == {"imports": 0, "tracks": 0, "candidates": 0}
    assert not dbp.exists()


# ─── Corpus candidates ────────────────────────────────────────────────────────


def test_filename_and_sha_matches_are_candidates(tmp_path):
    dbp = tmp_path / "s.db"
    digest = hashlib.sha256(TIMED_CSV).hexdigest()
    _snapshot(
        dbp,
        [
            _corpus_record(
                "mfl:1",
                callsign="OTHER",
                start="2020-01-01T00:00:00.000Z",
                end="2020-01-01T01:00:00.000Z",
                manifestations=[{"filenameRaw": "N540DB_2025-12-26.csv", "sourceSha256": digest}],
            )
        ],
    )
    stored = _store(dbp, TIMED_CSV, "N540DB_2025-12-26.csv")
    assert stored.candidate_count == 2
    candidates = ti.read_track_import(dbp, stored.import_id)["tracks"][0]["candidates"]
    assert sorted(c["basis"] for c in candidates) == ["source_filename", "source_sha256"]
    assert {c["binding_status"] for c in candidates} == {"candidate"}
    assert {c["corpus_uid"] for c in candidates} == {"mfl:1"}


def test_callsign_needs_overlapping_utc_time(tmp_path):
    dbp = tmp_path / "s.db"
    _snapshot(
        dbp,
        [
            _corpus_record("mfl:overlap", callsign="n540db ", start="2025-12-26T15:00:00.000Z",
                           end="2025-12-26T15:10:00.000Z"),
            _corpus_record("mfl:elsewhen", callsign="N540DB", start="2025-12-27T15:00:00.000Z",
                           end="2025-12-27T16:00:00.000Z"),
        ],
    )
    stored = _store(dbp, TIMED_CSV, "flight.csv")
    candidates = ti.read_track_import(dbp, stored.import_id)["tracks"][0]["candidates"]
    assert [(c["corpus_uid"], c["basis"], c["binding_status"]) for c in candidates] == [
        ("mfl:overlap", "callsign_time_overlap", "candidate")
    ]
    # With the file-name and SHA test above, every basis in CANDIDATE_BASES is produced.
    assert set(ti.CANDIDATE_BASES) == {"callsign_time_overlap", "source_filename", "source_sha256"}
    evidence = candidates[0]["evidence"]
    assert evidence["track_interval_utc"] == ["2025-12-26T15:09:42.000Z", "2025-12-26T15:10:42.000Z"]
    assert evidence["record_interval_utc"] == ["2025-12-26T15:00:00.000Z", "2025-12-26T15:10:00.000Z"]


def test_untimed_track_never_links_on_callsign(tmp_path):
    dbp = tmp_path / "s.db"
    _snapshot(dbp, [_corpus_record("mfl:1", callsign="N540DB", start="2025-12-26T15:00:00.000Z",
                                   end="2025-12-26T16:00:00.000Z")])
    stored = _store(dbp, UNTIMED_KML, "untimed.kml")
    assert stored.candidate_count == 0


def test_two_logical_flights_make_every_link_conflicting(tmp_path):
    dbp = tmp_path / "s.db"
    _snapshot(
        dbp,
        [
            _corpus_record("mfl:a", callsign="N540DB", start="2025-12-26T15:00:00.000Z",
                           end="2025-12-26T15:10:00.000Z"),
            _corpus_record("mfl:b", callsign="OTHER", start="2020-01-01T00:00:00.000Z",
                           end="2020-01-01T01:00:00.000Z",
                           manifestations=[{"filenameRaw": "flight.csv"}]),
        ],
    )
    stored = _store(dbp, TIMED_CSV, "flight.csv")
    detail = ti.read_track_import(dbp, stored.import_id)
    candidates = detail["tracks"][0]["candidates"]
    assert {c["corpus_uid"] for c in candidates} == {"mfl:a", "mfl:b"}
    assert {c["binding_status"] for c in candidates} == {"conflicting"}
    assert detail["tracks"][0]["candidate_status"] == "conflicting"


def test_same_logical_flight_in_two_snapshots_is_not_a_conflict(tmp_path):
    dbp = tmp_path / "s.db"
    record = _corpus_record("mfl:same", callsign="N540DB", start="2025-12-26T15:00:00.000Z",
                            end="2025-12-26T16:00:00.000Z")
    _snapshot(dbp, [record], source=b"snapshot-1")
    _snapshot(dbp, [record], source=b"snapshot-2")
    stored = _store(dbp, TIMED_CSV, "flight.csv")
    candidates = ti.read_track_import(dbp, stored.import_id)["tracks"][0]["candidates"]
    assert len(candidates) == 2
    assert {c["binding_status"] for c in candidates} == {"candidate"}


def test_candidates_never_modify_the_corpus(tmp_path):
    dbp = tmp_path / "s.db"
    _snapshot(dbp, [_corpus_record("mfl:1", callsign="N540DB", start="2025-12-26T15:00:00.000Z",
                                   end="2025-12-26T16:00:00.000Z",
                                   manifestations=[{"filenameRaw": "flight.csv"}])])
    before = _corpus_fingerprint(dbp)
    stored = _store(dbp, TIMED_CSV, "flight.csv")
    assert stored.candidate_count == 2
    ti.refresh_corpus_candidates(dbp)
    assert _corpus_fingerprint(dbp) == before
    conn = db.connect(dbp, readonly=True)
    try:
        statuses = {row[0] for row in conn.execute("SELECT identity_status FROM flight_corpus_records")}
        bound = conn.execute("SELECT COUNT(*) FROM flight_corpus_records WHERE analytical_flight_id IS NOT NULL")
        assert statuses == {"unresolved"}
        assert bound.fetchone()[0] == 0
    finally:
        conn.close()


def test_refresh_links_tracks_imported_before_the_corpus(tmp_path):
    dbp = tmp_path / "s.db"
    stored = _store(dbp, TIMED_CSV, "flight.csv")
    assert stored.candidate_count == 0
    _snapshot(dbp, [_corpus_record("mfl:late", callsign="N540DB", start="2025-12-26T15:00:00.000Z",
                                   end="2025-12-26T16:00:00.000Z")])
    summary = ti.refresh_corpus_candidates(dbp, refreshed_at="2026-12-22T00:00:00Z")
    assert summary == {"imports": 1, "tracks": 1, "candidates": 1}
    assert ti.list_track_imports(dbp)[0]["candidate_count"] == 1
    assert ti.refresh_corpus_candidates(dbp) == summary  # recompute is idempotent
