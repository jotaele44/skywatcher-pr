import json

import pytest

from skywatcher.corrim import scene_context as sc
from skywatcher.corrim.map_position import MapPosition, MapPositionError, position_from_points
from tests.scene_sweep_fixtures import PANEL_TEXT, POOL, TANKS, TRACK, frame, in_view, raw


@pytest.fixture(scope="module")
def setup():
    image = frame()
    state = sc.read_screen_state(image)
    return image, state, sc.make_views(image, state)[0]


def report(setup, *features, **kwargs):
    image, state, _ = setup
    return sc.sweep_context(
        image, source_sha256="a" * 64, answer={"features": list(features)}, runner={}, state=state, **kwargs
    )


def test_a_track_over_a_site_adds_nothing_by_itself(setup):
    x, y = TRACK[1]
    shed = raw(in_view(setup[2], (x - 90, y - 40, x + 90, y + 60)), "VAE-BLD-006", shape="RECTANGULAR")
    site = report(setup, shed)["sites"][0]
    assert site["flight_track"]["relation"] == "CROSSES"
    assert site["flight_track"]["counted"] is False
    assert site["salience"] == 0 and site["cues"] == []


def test_a_track_near_a_site_counts_once_two_ground_cues_exist(setup):
    tanks = [raw(in_view(setup[2], box)) for box in TANKS]
    site = report(setup, *tanks)["sites"][0]
    assert {cue["cue"] for cue in site["cues"]} == {
        "DISTINCT_STRUCTURE", "PAIRED_STRUCTURES", "PIXEL_CHECK_SUPPORTS", "FLIGHT_TRACK_NEAR"
    }
    assert site["salience"] == sum(cue["weight"] for cue in site["cues"])
    one = report(setup, tanks[0])["sites"][0]
    assert one["flight_track"]["relation"] == "NEAR" and one["flight_track"]["counted"] is False


def test_no_track_is_not_in_frame():
    image = frame(track=False)
    state = sc.read_screen_state(image)
    out = report((image, state, sc.make_views(image, state)[0]), raw(in_view(sc.make_views(image, state)[0], TANKS[0])))
    assert out["sites"][0]["flight_track"]["relation"] == "NOT_IN_FRAME"


def test_rejected_features_never_reach_a_site(setup):
    pin = raw(in_view(setup[2], (950, 400, 1000, 450)), "UNCATALOGUED")
    out = report(setup, pin)
    assert out["features"][0]["state"] == "REJECTED_BY_CHECK" and out["sites"] == []


def test_panel_stays_unbound_and_gives_the_registration(setup, tmp_path):
    out = report(setup, panel_text=PANEL_TEXT, history_path=tmp_path / "none.csv")
    assert out["panel"]["status"] == "PANEL_NOT_AT_VIEWPORT"
    assert out["aircraft_history"] == {"status": "NO_HISTORY_SOURCE", "registration": "N12345"}


def test_history_counts_captures_without_claiming_earlier_visits(tmp_path):
    path = tmp_path / "log.csv"
    path.write_text(
        "registration,filename_ts,review_status,capture_bbox_min_lon\n"
        "N1AB,2025-08-16T10:00:00,pending,\nN1AB,2025-08-16T11:00:00,pending,\nN1AB,2025-09-01T10:00:00,ok,\nN2,2025-01-01T00:00:00,ok,\n",
        encoding="utf-8",
    )
    found = sc.aircraft_history("n1ab", path)
    assert (found["captures"], found["days"], found["first_date"], found["last_date"]) == (3, 2, "2025-08-16", "2025-09-01")
    assert found["previous_visits_to_this_place"] == "NOT_ESTABLISHED"
    assert sc.aircraft_history("N9", path)["status"] == "NO_LOGGED_CAPTURES"
    assert sc.aircraft_history(None, path)["status"] == "NO_REGISTRATION"


def test_infrastructure_lookup_states(tmp_path):
    path = tmp_path / "assets.jsonl"
    path.write_text(json.dumps({"asset_id": "S1", "asset_subtype": "Substation", "lat": 18.0, "lon": -66.0, "evidence_tier": "T2"}) + "\n")
    look = sc.infrastructure_lookup
    assert look("VAE-INF-004", (18.0005, -66.0), path)["status"] == "MATCH"
    assert look("VAE-INF-004", (18.1, -66.0), path)["status"] == "NO_MATCH"
    assert look("VAE-INF-004", None, path)["status"] == "UNLOCATED"
    assert look("VAE-INF-009", (18.0, -66.0), path)["status"] == "NO_COVERAGE"  # no tank file beside it
    assert look("VAE-INF-009", None, None)["status"] == "NO_COVERAGE"
    assert look("VAE-VEG-008", None, path) is None


def write_tanks(tmp_path, *spots):
    (tmp_path / "hydro").mkdir()
    rows = [{"feature_id": f"T{i}", "feature_type": "tank", "lat": lat, "lon": lon} for i, (lat, lon) in enumerate(spots)]
    rows.append({"feature_id": "NOWHERE", "feature_type": "tank", "lat": None, "lon": None})
    (tmp_path / "hydro" / "features_tank.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    path = tmp_path / "utility_assets.jsonl"
    path.write_text("")
    return path


def test_tanks_come_from_the_hydro_inventory_and_are_counted(tmp_path):
    path = write_tanks(tmp_path, (18.0, -66.0), (18.0003, -66.0), (18.2, -66.0))
    pair = sc.infrastructure_lookup("VAE-INF-009", (18.0, -66.0), path)
    assert (pair["status"], pair["records_within_radius"], pair["asset_id"], pair["distance_m"]) == ("MATCH", 2, "T0", 0)
    assert "2 records" in pair["detail"] and "does not confirm identity" in pair["detail"]
    one = sc.infrastructure_lookup("VAE-INF-009", (18.2005, -66.0), path)
    assert one["records_within_radius"] == 1 and "1 record of" in one["detail"]
    none = sc.infrastructure_lookup("VAE-INF-009", (18.1, -66.0), path)
    assert none["status"] == "NO_MATCH" and "private" in none["detail"]
    assert sc.infrastructure_lookup("VAE-INF-009", None, path)["status"] == "UNLOCATED"


VIEW = (0, 100, 1000, 1100)


def points(*rows):
    return json.dumps([dict(zip(("x", "y", "lat", "lon"), row, strict=True)) for row in rows])


def test_two_points_position_the_whole_image():
    # 1 px = 1 m: 800 px apart both ways.
    east = 800 / (111_320 * 0.951057)
    north = 800 / 111_320
    fit = position_from_points(points((100, 1000, 18.0, -66.0), (900, 200, 18.0 + north, -66.0 + east)), VIEW)
    assert fit.metres_per_px == pytest.approx(1.0, abs=0.001) and fit.point_error_m < 1
    assert fit.locate(100, 1000) == pytest.approx((18.0, -66.0), abs=1e-5)
    assert fit.locate(500, 600) == pytest.approx((18.0 + north / 2, -66.0 + east / 2), abs=1e-5)
    assert set(fit.to_dict()) == {"status", "metres_per_px", "point_error_m"}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[", "two points"),
        ("[1, 2]", "two points"),
        (points((100, 1000, 18.0, -66.0)), "two points"),
        (points((100, 1000, float("nan"), -66.0), (900, 200, 18.1, -65.9)), "two points"),
        (points((100, 50, 18.0, -66.0), (900, 200, 18.1, -65.9)), "visible map"),
        (points((100, 1000, -66.0, 18.0), (900, 200, -65.9, 18.1)), "Puerto Rico"),
        (points((100, 1000, 18.0, -66.0), (120, 980, 18.001, -65.999)), "too close"),
        (points((900, 200, 18.0, -66.0), (100, 1000, 18.1, -65.9)), "north-up"),  # swapped
        (points((100, 1000, 18.0, -66.0), (900, 200, 18.0, -66.0)), "north-up"),  # same place twice
        (points((100, 1000, 18.0, -66.0), (900, 200, 18.1, -65.95)), "north-up"),  # wrong digit
    ],
)
def test_points_that_cannot_position_an_image_are_refused(text, message):
    with pytest.raises(MapPositionError, match=message):
        position_from_points(text, VIEW)


def test_an_export_of_a_matched_tank_does_not_give_the_place_away(setup, tmp_path):
    path = write_tanks(tmp_path, (18.12345, -66.54321))
    position = MapPosition(lambda x, y: (18.12345, -66.54321), 1.0, 0.0)
    out = report(setup, raw(in_view(setup[2], TANKS[0])), assets_path=path, position=position)
    assert out["features"][0]["infrastructure"]["status"] == "MATCH"
    assert out["map_position"]["status"] == "SET_FROM_TWO_POINTS"
    assert "18.123" not in json.dumps(out) and "66.543" not in json.dumps(out)
    export = sc.redact_for_export(out)
    assert export["features"][0]["infrastructure"] == {"status": "MATCH"}
    assert "T0" not in json.dumps(export)


def test_export_redacts_anything_not_clearly_non_residential(setup, tmp_path):
    secret = "Behind 12 Calle Example"
    path = tmp_path / "assets.jsonl"
    path.write_text(json.dumps({"asset_id": "S1", "asset_subtype": "Substation", "lat": 18.0, "lon": -66.0}) + "\n")
    out = report(
        setup,
        raw(in_view(setup[2], POOL), "VAE-BLD-008", label=secret, visible_evidence=[secret],
            ordinary_explanations=[secret], ruled_out=[secret], setting="UNCLEAR"),
        raw(in_view(setup[2], TANKS[1]), "VAE-INF-004", label="Yard", setting="RESIDENTIAL", shape="RECTANGULAR"),
        raw(in_view(setup[2], TANKS[0]), label="Tank"),
        assets_path=path, position=MapPosition(lambda x, y: (18.0, -66.0), 1.0, 0.0),
    )
    export = sc.redact_for_export(out)
    text = json.dumps(export)
    assert secret not in text and "S1" not in text and "a" * 64 not in text
    assert export["features"][0]["label"] == "Swimming pool" and export["features"][0]["redacted"]
    assert export["features"][2]["label"] == "Tank"
    assert secret in json.dumps(out)  # the on-screen report is untouched
    for word in ("latitude", "longitude", '"lat"', '"lon"', "filename"):
        assert word not in text


def test_report_never_states_purpose_or_ownership(setup):
    out = report(setup, raw(in_view(setup[2], TANKS[0])))
    keys = json.dumps(out).lower()
    for word in ('"purpose"', '"intent"', '"mission"', '"owner"', '"occupant"', '"probability"'):
        assert word not in keys
    assert out["review_required"] is True
