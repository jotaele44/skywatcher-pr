"""Time-in-AOI, what-if zone and relation lines (src/skywatcher/gis_airspace.py)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from skywatcher import gis_airspace as air
from skywatcher import gis_query as gq

jsonschema = pytest.importorskip("jsonschema")

ROOT = Path(__file__).resolve().parents[1]
T0 = 1_767_225_600  # 2026-01-01T00:00:00Z

SQUARE = {
    "type": "polygon",
    "geojson": {
        "type": "Polygon",
        "coordinates": [[[-66.1, 18.40], [-66.0, 18.40], [-66.0, 18.48], [-66.1, 18.48], [-66.1, 18.40]]],
    },
}


def area():
    return gq.parse_geometry(SQUARE)


def eastbound(lat=18.44, step=0.04, count=11, start=-66.20, every=60):
    return [air.TrackPoint(start + step * i, lat, T0 + every * i) for i in range(count)]


def test_entry_and_exit_are_interpolated_between_samples():
    result = air.time_in_area(eastbound(), area())
    (interval,) = result["intervals"]
    assert interval["enter_utc"] == "2026-01-01T00:02:30Z"  # crosses -66.10 halfway between samples 2 and 3
    assert interval["exit_utc"] == "2026-01-01T00:05:00Z"  # the sample on -66.00 is on the boundary, inside
    assert interval["seconds"] == 150.0
    assert result["seconds_inside"] == 150.0
    assert result["entered"] is True and result["points_inside"] == 3


def test_a_track_that_never_comes_close_does_not_enter():
    result = air.time_in_area(eastbound(lat=18.0), area())
    assert result["entered"] is False and result["intervals"] == []


def test_a_segment_that_clips_the_area_between_samples_is_a_transit_without_duration():
    # Two samples far either side of the square, 10 minutes apart, joined by a segment through it.
    track = [air.TrackPoint(-66.3, 18.44, T0), air.TrackPoint(-65.8, 18.44, T0 + 600)]
    result = air.time_in_area(track, area())
    assert result["intervals"] == [] and result["seconds_inside"] == 0
    assert result["transits_between_samples"] == 1 and result["entered"] is True


def test_a_track_that_starts_inside_and_ends_inside_is_open_at_the_end():
    track = [air.TrackPoint(-66.05, 18.44, T0), air.TrackPoint(-66.04, 18.44, T0 + 60)]
    (interval,) = air.time_in_area(track, area())["intervals"]
    assert interval["starts_inside"] and interval["open_at_end"] and interval["seconds"] == 60.0


def test_unsorted_samples_are_ordered_by_time():
    shuffled = list(reversed(eastbound()))
    assert air.time_in_area(shuffled, area())["seconds_inside"] == 150.0


def _zone_result(**overrides):
    obs = {
        "type": "Feature",
        "id": "syn-1",
        "geometry": {"type": "Point", "coordinates": [-66.05, 18.44]},
        "properties": {"observation_id": "syn-1"},
    }
    kwargs = {
        "tracks": {"abc123": eastbound()},
        "point_layers": {"observations": [obs]},
        "zones": [],
        "areas_at": lambda lon, lat: [("municipio", "72127", "San Juan")],
        "time_range": None,
    }
    kwargs.update(overrides)
    return air.what_if_zone(SQUARE, area(), **kwargs)


def test_what_if_zone_is_a_valid_hypothesis_and_never_persisted():
    document = _zone_result()
    jsonschema.validate(document, json.loads((ROOT / "schemas" / "gis_scenario_result_v1.schema.json").read_text()))
    assert document["evidence_state"] == "HYPOTHESIS" and document["persisted"] is False
    assert {(i["layer_id"], i["feature_id"]) for i in document["impacted"]} == {
        ("adsb_tracks", "abc123"),
        ("observations", "syn-1"),
    }
    assert document["affected_areas"] == [{"area_type": "municipio", "area_id": "72127", "name": "San Juan"}]
    assert any("not an airspace rule" in note for note in document["notes"])


def test_what_if_zone_is_deterministic_and_says_when_there_are_no_tracks():
    a, b = _zone_result(), _zone_result()
    assert a["scenario_id"] == b["scenario_id"]
    empty = _zone_result(tracks={}, point_layers={})
    assert empty["impacted"] == [] and any("No ADS-B track samples" in n for n in empty["notes"])


def _airport(code, lon, lat):
    return {
        "type": "Feature",
        "id": code,
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {"name": code},
    }


def test_nearest_airport_relation_picks_the_closest_one():
    airports = [_airport("TJSJ", -66.0012, 18.4394), _airport("TJBQ", -67.1299, 18.4949)]
    (line,) = air.nearest_airport_relations({"abc123": [-66.0, 18.45]}, airports)
    props = line["properties"]
    assert props["target_id"] == "TJSJ" and props["method"] == "proximity" and props["relation"] == "nearest_airport"
    assert 0 < props["distance_m"] < 2000
    assert line["geometry"]["type"] == "LineString"


def test_corridor_relation_requires_containment():
    corridor = {
        "type": "Feature",
        "id": "C1",
        "geometry": {"type": "Polygon", "coordinates": [[[-66.1, 18.4], [-66.0, 18.4], [-66.0, 18.5], [-66.1, 18.5], [-66.1, 18.4]]]},
        "properties": {"name": "C1"},
    }
    inside = air.corridor_relations({"in": [-66.05, 18.45], "out": [-65.0, 18.45]}, [corridor])
    assert [r["properties"]["aircraft_id"] for r in inside] == ["in"]
    assert inside[0]["properties"]["method"] == "containment"


def test_time_in_area_infers_nothing_across_a_long_gap():
    area = gq.parse_geometry(SQUARE)
    lon, lat = -66.0, 18.45
    points = [air.TrackPoint(lon, lat, t) for t in (0, 60, 60 + air.MAX_GAP_S + 1, 120 + air.MAX_GAP_S + 1)]
    result = air.time_in_area(points, area)
    assert result["entered"] and result["seconds_inside"] == 120
    assert [iv["open_at_end"] for iv in result["intervals"]] == [True, True]
    # Outside on both sides of the gap: a straight line through the area is not a transit.
    apart = [air.TrackPoint(-67.5, lat, 0), air.TrackPoint(-64.5, lat, air.MAX_GAP_S + 1)]
    assert air.time_in_area(apart, area)["entered"] is False
