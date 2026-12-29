import json

import pytest

from skywatcher.corrim import scene_context as sc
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
    assert look("VAE-INF-009", (18.0, -66.0), path)["status"] == "NO_COVERAGE"  # no tank records
    assert look("VAE-INF-009", None, None)["status"] == "NO_COVERAGE"
    assert look("VAE-VEG-008", None, path) is None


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
        assets_path=path, locate=lambda x, y: (18.0, -66.0),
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
