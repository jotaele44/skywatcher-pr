"""/api/api/gis/* endpoints on the served app (server.backend.main) over the committed corpora."""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
jsonschema = pytest.importorskip("jsonschema")

from starlette.testclient import TestClient  # noqa: E402

import server.backend.gis_wiring as wiring  # noqa: E402
import server.backend.main as backend  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
T0 = 1_767_225_600  # 2026-01-01T00:00:00Z

SQUARE = {
    "type": "polygon",
    "geojson": {
        "type": "Polygon",
        "coordinates": [[[-66.1, 18.40], [-66.0, 18.40], [-66.0, 18.48], [-66.1, 18.48], [-66.1, 18.40]]],
    },
}


def _schema(name: str) -> dict:
    return json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def client():
    with TestClient(backend.app) as c:
        yield c


@pytest.fixture()
def adsb(tmp_path, monkeypatch):
    """One eastbound aircraft crossing the SQUARE, served from a throwaway poller DB."""
    db = tmp_path / "skywatcher.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE adsb_state_vectors (icao24 TEXT, callsign TEXT, latitude REAL, longitude REAL, time_position INTEGER)"
    )
    for i in range(11):
        conn.execute(
            "INSERT INTO adsb_state_vectors VALUES (?,?,?,?,?)",
            ("abc123", "TEST1 ", 18.44, -66.20 + 0.04 * i, T0 + 60 * i),
        )
    conn.commit()
    conn.close()
    monkeypatch.setattr(backend, "ADSB_DB", db)
    monkeypatch.setattr(wiring, "_sources", dataclasses.replace(wiring._src(), adsb_db=db))
    return "abc123"


def test_catalog_validates_and_marks_unbacked_layers_unavailable(client):
    document = client.get("/api/gis/catalog").json()
    jsonschema.validate(document, _schema("gis_layer_catalog_v1.schema.json"))
    by_id = {layer["layer_id"]: layer for layer in document["layers"]}
    assert document["producer_repo"] == "skywatcher-pr"
    assert by_id["airports"]["data_available"] is True
    assert by_id["n400ah_tracks"]["data_available"] is False
    assert by_id["n400ah_tracks"]["status"] == "blocked"


def test_layers_are_served_with_ids_and_unknown_layers_404(client):
    airports = client.get("/api/gis/layers/airports.geojson").json()
    assert len(airports["features"]) >= 19 and all(f["id"] for f in airports["features"])
    zones = client.get("/api/gis/layers/restricted_zones.geojson").json()["features"]
    assert zones and all(f["geometry"]["type"] == "Polygon" for f in zones)
    assert client.get("/api/gis/layers/n400ah_tracks.geojson").status_code == 404
    assert client.get("/api/gis/layers/not_a_layer.geojson").status_code == 404


def test_search_finds_an_airport_by_iata_code(client):
    hits = client.get("/api/gis/search", params={"q": "SJU", "layers": "airports"}).json()["hits"]
    assert hits[0]["feature_id"] == "TJSJ" and hits[0]["layer_id"] == "airports"


def test_identify_reports_municipio_and_modelled_zone_membership(client):
    body = client.get("/api/gis/identify", params={"lon": -66.0012, "lat": 18.4394, "tol_m": 200}).json()
    ids = {(h["layer_id"], h["feature_id"]) for h in body["hits"]}
    assert ("airports", "TJSJ") in ids and ("observations", "syn-air-0001") in ids
    assert body["location"]["municipio"]["name"] == "Carolina"
    assert "SJU" in {z["id"] for z in body["location"]["inside_zones"]}
    assert "modelled" in body["location"]["zones_note"]


def test_query_validates_and_matches_a_direct_count(client):
    body = client.post("/api/gis/query", json={"geometry": SQUARE, "layers": ["airports", "observations"]}).json()
    jsonschema.validate(body, _schema("gis_query_v1.schema.json"))
    airports = client.get("/api/gis/layers/airports.geojson").json()["features"]
    expected = sum(1 for f in airports if -66.1 <= f["geometry"]["coordinates"][0] <= -66.0 and 18.4 <= f["geometry"]["coordinates"][1] <= 18.48)
    assert {r["layer_id"]: r["matched_count"] for r in body["layers"]}["airports"] == expected


def test_observation_time_range_filters_by_event_datetime(client):
    inside = {"start": "2026-05-20T09:00:00", "end": "2026-05-20T10:05:00"}
    outside = {"start": "2027-01-01", "end": "2027-12-31"}
    base = {"geometry": SQUARE, "layers": ["observations"]}
    assert client.post("/api/gis/query", json={**base, "time_range": inside}).json()["total_matched"] == 1
    assert client.post("/api/gis/query", json={**base, "time_range": outside}).json()["total_matched"] == 0


def test_export_is_refused_for_restricted_layers_and_allowed_for_public_ones(client):
    refused = client.post("/api/gis/export", json={"geometry": SQUARE, "layers": ["adsb_tracks"]})
    assert refused.status_code == 403
    ok = client.post("/api/gis/export", json={"geometry": SQUARE, "layers": ["airports"], "format": "csv"})
    assert ok.status_code == 200
    assert list(csv.reader(io.StringIO(ok.text)))[0]


def test_imported_tracks_layer_is_restricted_and_empty_until_a_file_is_imported(
    client, monkeypatch, tmp_path, adsb
):
    # A poller database without the migration 0004 tables, then no database at all.
    for db in (backend.ADSB_DB, tmp_path / "missing.db"):
        monkeypatch.setattr(backend, "ADSB_DB", db)
        monkeypatch.setattr(wiring, "_sources", dataclasses.replace(wiring._src(), adsb_db=db))
        layers = {entry["layer_id"]: entry for entry in client.get("/api/gis/catalog").json()["layers"]}
        layer = layers["imported_tracks"]
        assert layer["access_default"] == "RESTRICTED" and layer["data_available"] is False
        assert layer["geometry_types"] == ["LineString"] and layer["exportable"] is False
        served = client.get("/api/gis/layers/imported_tracks.geojson")
        assert served.status_code == 200 and served.json()["features"] == []
    refused = client.post("/api/gis/export", json={"geometry": SQUARE, "layers": ["imported_tracks"]})
    assert refused.status_code == 403
    assert not (tmp_path / "missing.db").exists()


def test_tracks_in_area_without_a_poller_db_is_empty_not_an_error(client, monkeypatch, tmp_path):
    monkeypatch.setattr(backend, "ADSB_DB", tmp_path / "missing.db")
    monkeypatch.setattr(wiring, "_sources", dataclasses.replace(wiring._src(), adsb_db=tmp_path / "missing.db"))
    body = client.post("/api/gis/tracks/aoi", json={"geometry": SQUARE}).json()
    assert body["aircraft"] == [] and body["source_available"] is False


def test_tracks_in_area_reports_entry_exit_and_seconds_inside(client, adsb):
    body = client.post("/api/gis/tracks/aoi", json={"geometry": SQUARE}).json()
    (aircraft,) = body["aircraft"]
    assert aircraft["icao24"] == adsb and aircraft["seconds_inside"] == 150.0
    assert aircraft["first_entry_utc"] == "2026-01-01T00:02:30Z"
    assert body["evidence_state"] == "COMPUTED"
    # A time range that ends before the aircraft arrives excludes it.
    early = client.post("/api/gis/tracks/aoi", json={"geometry": SQUARE, "time_range": {"start": "2026-01-01T00:00:00", "end": "2026-01-01T00:01:00"}}).json()
    assert early["aircraft"] == []


def test_what_if_zone_is_a_hypothesis_that_includes_tracks_and_observations(client, adsb):
    body = client.post("/api/gis/scenario", json={"geometry": SQUARE}).json()
    jsonschema.validate(body, _schema("gis_scenario_result_v1.schema.json"))
    assert body["evidence_state"] == "HYPOTHESIS" and body["persisted"] is False
    impacted = {(i["layer_id"], i["feature_id"]) for i in body["impacted"]}
    assert ("adsb_tracks", adsb) in impacted and ("observations", "syn-air-0001") in impacted
    assert any("synthetic" in note for note in body["notes"])


def test_scenario_rejects_non_point_layers_and_bad_geometry(client):
    assert client.post("/api/gis/scenario", json={"geometry": SQUARE, "point_layers": ["corridors"]}).status_code == 422
    assert client.post("/api/gis/scenario", json={"geometry": {"type": "nope"}}).status_code == 422


def test_history_for_an_aircraft_and_an_observation(client, adsb):
    track = client.get(f"/api/gis/features/adsb_tracks/{adsb}/history").json()
    assert track["event_count"] == 11 and track["events"][0]["time_utc"] == "2026-01-01T00:00:00Z"
    obs = client.get("/api/gis/features/observations/syn-air-0001/history").json()
    assert obs["event_count"] == 1 and obs["events"][0]["synthetic"] in (True, "true", "True")
    assert client.get("/api/gis/features/observations/missing/history").status_code == 404
    assert client.get("/api/gis/features/airports/TJSJ/history").status_code == 404


def test_relations_link_the_aircraft_to_its_nearest_airport(client, adsb):
    features = client.get("/api/gis/layers/aircraft_relations.geojson").json()["features"]
    nearest = [f for f in features if f["properties"]["relation"] == "nearest_airport"]
    assert nearest and nearest[0]["properties"]["method"] == "proximity"


def _fill(db, rows):
    with sqlite3.connect(db) as conn:
        conn.executemany("INSERT INTO adsb_state_vectors VALUES (?,?,?,?,?)", rows)


def test_more_samples_than_the_limit_never_drop_an_aircraft(client, adsb, monkeypatch):
    """The old query stopped at 200,000 rows in address order, so US aircraft (a...) vanished."""
    per_aircraft = 6_800
    addresses = [f"{first}0000{second}" for first in "012345678a" for second in "123"]
    _fill(backend.ADSB_DB, (
        (hex_id, "X", 18.0 + i / 1e5, -66.0, T0 + 10 * i) for hex_id in addresses for i in range(per_aircraft)
    ))
    features = client.get("/api/gis/layers/adsb_tracks.geojson").json()["features"]
    by_id = {f["id"]: f for f in features}
    assert set(addresses) <= set(by_id) and adsb in by_id
    last = by_id["a00003"]
    assert last["geometry"]["coordinates"][-1] == [-66.0, 18.0 + (per_aircraft - 1) / 1e5]  # newest point kept
    assert last["properties"]["point_count"] == per_aircraft > last["properties"]["points_drawn"]
    body = client.post("/api/gis/tracks/aoi", json={"geometry": SQUARE}).json()
    assert body["aircraft_considered"] == len(addresses) + 1
    assert body["sampling"]["one_in"] == 2 and body["sampling"]["samples_recorded"] == len(addresses) * per_aircraft + 11
    index = client.get("/api/geo/tracks").json()
    assert {row["icao24"] for row in index} == set(addresses) | {adsb}


def test_without_a_time_range_only_the_last_recorded_day_is_used(client, adsb):
    _fill(backend.ADSB_DB, [("old001", None, 18.44, -66.0, T0 - 90_000 + 60 * i) for i in range(5)])
    body = client.post("/api/gis/tracks/aoi", json={"geometry": SQUARE}).json()
    assert body["sampling"]["window_defaulted"] is True and body["aircraft_considered"] == 1
    scenario = client.post("/api/gis/scenario", json={"geometry": SQUARE}).json()
    assert any("last 24 recorded hours" in note for note in scenario["notes"])
    asked = client.post("/api/gis/tracks/aoi", json={
        "geometry": SQUARE, "time_range": {"start": "2025-12-30T00:00:00", "end": "2026-01-02T00:00:00"}}).json()
    assert asked["aircraft_considered"] == 2 and asked["sampling"]["window_defaulted"] is False
    # One aircraft's history is complete; its map track is its own last day.
    history = client.get("/api/gis/features/adsb_tracks/old001/history").json()
    assert history["event_count"] == 5
    track = client.get("/api/geo/tracks/old001.geojson").json()["features"][0]
    assert track["properties"]["point_count"] == 5
