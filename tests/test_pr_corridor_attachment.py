import pytest

from skywatcher.fusion.coastal_corridor_index import (
    DEFAULT_CORRIDORS,
    attach_corridor,
    haversine_km,
)


def test_attach_corridor_matches_regional_zone():
    event = attach_corridor({"lat": 18.45, "lon": -66.09})

    assert event["corridor_id"] == "sj_corridor"
    assert event["corridor_distance_km"] < 5


def test_attach_corridor_returns_none_outside_radius():
    event = attach_corridor({"lat": 17.0, "lon": -70.0})

    assert event["corridor_id"] is None


def test_point_inside_a_corridor_is_kept_when_another_centre_is_nearer():
    # Inside the 30 km Ceiba corridor, but closer to San Juan's centre, whose own
    # 25 km radius does not reach it.
    point = {"lat": 18.3473, "lon": -65.8629}
    by_id = {str(c["corridor_id"]): c for c in DEFAULT_CORRIDORS}
    distances = {
        cid: haversine_km(point["lat"], point["lon"], float(c["center_lat"]), float(c["center_lon"]))
        for cid, c in by_id.items()
    }
    assert distances["sj_corridor"] < distances["ceiba_vieques_corridor"] < 30.0
    assert distances["sj_corridor"] > 25.0

    event = attach_corridor(point)

    assert event["corridor_id"] == "ceiba_vieques_corridor"
    assert event["corridor_distance_km"] == round(distances["ceiba_vieques_corridor"], 3)


@pytest.mark.parametrize(
    "event",
    [{}, {"lat": 18.45}, {"lat": None, "lon": -66.09}, {"lat": "n/a", "lon": -66.09},
     {"lat": float("nan"), "lon": -66.09}, {"lat": 91.0, "lon": 181.0}, {"lat": True, "lon": True}],
)
def test_missing_or_invalid_coordinates_are_not_placed_at_zero(event):
    null_island = [{"corridor_id": "null_island", "name": "x", "center_lat": 0.0, "center_lon": 0.0, "radius_km": 500.0}]

    enriched = attach_corridor(event, null_island)

    assert enriched["corridor_id"] is None
    assert enriched["corridor_distance_km"] is None
