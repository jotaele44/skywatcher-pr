"""Gate: the imported-track-file API parses server-side, stores exact bytes, and is write-guarded."""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from starlette.testclient import TestClient  # noqa: E402

import server.backend.gis_wiring as wiring  # noqa: E402
import server.backend.main as backend  # noqa: E402
import server.backend.track_import_router as track_router  # noqa: E402

AUTH = {"Authorization": "Bearer test-token"}
KML = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<kml xmlns="http://www.opengis.net/kml/2.2" xmlns:gx="http://www.google.com/kml/ext/2.2">'
    b"<Document><name>N1/TEST1</name><Placemark><name>trail</name><gx:Track>"
    b"<when>2026-01-01T00:00:00Z</when><gx:coord>-66.10 18.40 100</gx:coord>"
    b"<when>2026-01-01T00:01:00Z</when><gx:coord>-66.05 18.44 200</gx:coord>"
    b"<when>2026-01-01T00:02:00Z</when><gx:coord>-66.00 18.46 300</gx:coord>"
    b"</gx:Track></Placemark></Document></kml>"
)


def _payload(data: bytes, name: str = "flight.kml") -> dict:
    return {"source_bytes_base64": base64.b64encode(data).decode("ascii"), "source_filename": name}


@pytest.fixture()
def api(tmp_path, monkeypatch):
    dbp = tmp_path / "skywatcher.db"
    monkeypatch.setattr(backend, "ADSB_DB", dbp)
    monkeypatch.setattr(backend, "_WRITE_TOKEN", "test-token")
    monkeypatch.setattr(wiring, "_sources", dataclasses.replace(wiring._src(), adsb_db=dbp))
    with TestClient(backend.app) as client:
        yield client, dbp


def test_list_does_not_create_a_missing_database(api):
    client, dbp = api
    response = client.get("/api/tracks/imported")
    assert response.status_code == 200
    assert response.json() == []
    assert client.get("/api/tracks/imported/1").status_code == 404
    assert client.get("/api/tracks/imported/1.geojson").status_code == 404
    assert client.get("/api/tracks/imported/1/source").status_code == 404
    assert not dbp.exists()


def test_writes_require_authorization(api):
    client, dbp = api
    assert client.post("/api/tracks/imported", json=_payload(KML)).status_code == 401
    assert client.post("/api/tracks/imported/bindings/refresh").status_code == 401
    assert not dbp.exists()


def test_import_stores_exact_bytes_and_is_idempotent(api):
    client, _ = api
    first = client.post("/api/tracks/imported", headers=AUTH, json=_payload(KML))
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["source_sha256"] == hashlib.sha256(KML).hexdigest()
    assert (body["track_count"], body["point_count"], body["duplicate"]) == (1, 3, False)
    assert body["manifestation"] == "KML_GX_TRACK"

    again = client.post("/api/tracks/imported", headers=AUTH, json=_payload(KML, "copy.kml"))
    assert again.status_code == 200
    assert again.json()["import_id"] == body["import_id"]
    assert again.json()["duplicate"] is True

    listed = client.get("/api/tracks/imported").json()
    assert [row["import_id"] for row in listed] == [body["import_id"]]

    detail = client.get(f"/api/tracks/imported/{body['import_id']}").json()
    assert detail["import"]["crs_basis"] == "format_spec"
    assert detail["tracks"][0]["callsign_raw"] == "TEST1"
    assert detail["tracks"][0]["time_basis"] == "timestamped"

    source = client.get(f"/api/tracks/imported/{body['import_id']}/source")
    assert source.status_code == 200
    assert source.content == KML
    assert source.headers["x-content-sha256"] == body["source_sha256"]
    assert "attachment" in source.headers["content-disposition"]
    assert source.headers["content-type"].startswith("application/vnd.google-earth.kml+xml")


def test_geojson_export_and_gis_layer_agree(api):
    client, _ = api
    import_id = client.post("/api/tracks/imported", headers=AUTH, json=_payload(KML)).json()["import_id"]
    exported = client.get(f"/api/tracks/imported/{import_id}.geojson")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/geo+json")
    (feature,) = exported.json()["features"]
    assert feature["geometry"]["coordinates"] == [[-66.1, 18.4], [-66.05, 18.44], [-66.0, 18.46]]

    layer = client.get("/api/gis/layers/imported_tracks.geojson").json()
    assert layer["gis_layer"]["exists"] is True
    (gis_feature,) = layer["features"]
    assert gis_feature["id"] == str(feature["properties"]["track_id"])
    assert gis_feature["geometry"] == feature["geometry"]

    catalog = {entry["layer_id"]: entry for entry in client.get("/api/gis/catalog").json()["layers"]}
    assert catalog["imported_tracks"]["data_available"] is True
    assert catalog["imported_tracks"]["exportable"] is False

    hits = client.get("/api/gis/search", params={"q": "TEST1", "layers": "imported_tracks"}).json()["hits"]
    assert hits and hits[0]["layer_id"] == "imported_tracks"


def test_a_track_over_the_map_share_is_thinned_on_the_map_and_exported_whole(api):
    from skywatcher.fr24.track_imports import MAX_TRACK_FEATURE_POINTS

    client, _ = api
    points = MAX_TRACK_FEATURE_POINTS + 50
    rows = ["UTC,Latitude,Longitude"] + [
        f"2026-01-01T{i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}Z,{18 + i * 1e-6:.6f},{-66 + i * 1e-6:.6f}"
        for i in range(points)
    ]
    data = ("\n".join(rows) + "\n").encode()
    stored = client.post("/api/tracks/imported", headers=AUTH, json=_payload(data, "long.csv"))
    assert stored.status_code == 201 and stored.json()["point_count"] == points

    (exported,) = client.get(f"/api/tracks/imported/{stored.json()['import_id']}.geojson").json()["features"]
    assert len(exported["geometry"]["coordinates"]) == points
    assert exported["properties"]["simplified"] is False

    (drawn,) = client.get("/api/gis/layers/imported_tracks.geojson").json()["features"]
    assert drawn["properties"]["simplified"] is True
    assert drawn["properties"]["rendered_point_count"] == MAX_TRACK_FEATURE_POINTS
    assert len(drawn["geometry"]["coordinates"]) == MAX_TRACK_FEATURE_POINTS
    assert drawn["geometry"]["coordinates"][0] == exported["geometry"]["coordinates"][0]
    assert drawn["geometry"]["coordinates"][-1] == exported["geometry"]["coordinates"][-1]


def test_gis_layer_is_empty_and_unavailable_without_imports(api):
    client, dbp = api
    layer = client.get("/api/gis/layers/imported_tracks.geojson").json()
    assert layer["features"] == []
    assert layer["gis_layer"]["exists"] is False
    assert not dbp.exists()


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"source_bytes_base64": base64.b64encode(KML).decode()}, 400),
        (_payload(KML, "flight.png"), 400),
        ({"source_bytes_base64": "%%%not-base64%%%", "source_filename": "a.kml"}, 400),
        ({"source_filename": "a.kml"}, 400),
    ],
)
def test_bad_requests_are_400_and_store_nothing(api, payload, status):
    client, dbp = api
    assert client.post("/api/tracks/imported", headers=AUTH, json=payload).status_code == status
    assert not dbp.exists()


def test_oversized_upload_is_413(api, monkeypatch):
    client, dbp = api
    monkeypatch.setattr(track_router, "MAX_UPLOAD_BYTES", 10)
    assert client.post("/api/tracks/imported", headers=AUTH, json=_payload(KML)).status_code == 413
    assert not dbp.exists()


def test_unparseable_file_is_422_with_its_status_and_stores_nothing(api):
    client, dbp = api
    hostile = b'<?xml version="1.0"?><!DOCTYPE k [<!ENTITY a "b">]><kml>&a;</kml>'
    response = client.post("/api/tracks/imported", headers=AUTH, json=_payload(hostile))
    assert response.status_code == 422
    assert response.json()["detail"]["status"] == "MALFORMED_XML"
    empty = client.post("/api/tracks/imported", headers=AUTH, json=_payload(b"lat,lon\n", "e.csv"))
    assert empty.status_code == 422
    assert empty.json()["detail"]["status"] == "EMPTY_TRACK"
    legacy = '<?xml version="1.0" encoding="shift_jis"?><kml/>'.encode("shift_jis")
    unsupported = client.post("/api/tracks/imported", headers=AUTH, json=_payload(legacy))
    assert unsupported.status_code == 422
    assert unsupported.json()["detail"]["diagnostics"]["reason"] == "unsupported_encoding"
    assert not dbp.exists()


def test_refresh_recomputes_candidates(api):
    client, _ = api
    client.post("/api/tracks/imported", headers=AUTH, json=_payload(KML))
    record = {
        "corpusUid": "mfl:test1",
        "monthBucket": "2026-01",
        "sourceFlightIdRaw": "t1",
        "callsignRaw": "TEST1",
        "pointCount": 3,
        "startTimeUtc": "2026-01-01T00:00:30.000Z",
        "endTimeUtc": "2026-01-01T00:05:00.000Z",
        "start": {"lat": 18.4, "lon": -66.1},
        "end": {"lat": 18.46, "lon": -66.0},
        "sourceManifestations": [],
        "raw": {"fid": "t1"},
    }
    snapshot = client.post(
        "/api/flight-corpus/archive/snapshots",
        headers=AUTH,
        json={
            "source_bytes_base64": base64.b64encode(b"mfl").decode(),
            "source_kind": "master_flight_log_html",
            "format_name": "master-flight-log-backup",
            "records": [record],
        },
    )
    assert snapshot.status_code == 200, snapshot.text
    refreshed = client.post("/api/tracks/imported/bindings/refresh", headers=AUTH)
    assert refreshed.status_code == 200
    assert refreshed.json() == {"imports": 1, "tracks": 1, "candidates": 1}
    (row,) = client.get("/api/tracks/imported").json()
    assert row["candidate_count"] == 1 and row["conflicting_count"] == 0


def test_router_fails_closed_without_main_bindings(monkeypatch):
    from fastapi import FastAPI

    with pytest.raises(Exception) as excinfo:
        track_router.require_track_import_access()
    assert getattr(excinfo.value, "status_code", None) == 503
    monkeypatch.setattr(track_router, "_database", None)
    with pytest.raises(Exception) as excinfo:
        track_router.track_import_db_path()
    assert getattr(excinfo.value, "status_code", None) == 503
    bare = FastAPI()
    bare.include_router(track_router.router)
    with TestClient(bare) as client:
        assert client.get("/api/tracks/imported").status_code == 503
        assert client.post("/api/tracks/imported", json=_payload(KML)).status_code == 503


def test_no_route_takes_the_database_path_as_a_parameter():
    """The path is configuration, read inside each handler, never a handler parameter."""
    import inspect

    from fastapi.routing import APIRoute

    routes = [route for route in track_router.router.routes if isinstance(route, APIRoute)]
    assert len(routes) == 6
    for route in routes:
        assert set(inspect.signature(route.endpoint).parameters) <= {"payload", "response", "import_id"}, route.path
