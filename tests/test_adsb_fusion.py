"""Merging several feeds into one record per aircraft."""

from adsb.fusion import FeedReport, conflicts, fuse
from adsb.providers.readsb_v2 import readsb_to_state

NOW = 1_700_000_000.0


def _ac(hex_id="a1b2c3", seen_pos=1.0, lat=18.2, lon=-66.4, **extra):
    return {"hex": hex_id, "lat": lat, "lon": lon, "seen_pos": seen_pos, **extra}


def _fuse(*reports, max_age_s=120):
    return {ac["hex"]: ac for ac in fuse(reports, NOW, max_age_s=max_age_s)}


def test_the_freshest_position_wins_and_the_rest_fill_gaps():
    a = FeedReport("adsbfi", NOW, [_ac(seen_pos=9, lat=18.20, alt_baro=5000, r="N1", flight="OLD")])
    b = FeedReport("opensky", NOW, [_ac(seen_pos=1, lat=18.21, alt_baro=5200, flight="NEW", r="")])
    ac = _fuse(a, b)["a1b2c3"]
    assert (ac["lat"], ac["alt_baro"], ac["flight"], ac["r"]) == (18.21, 5200, "NEW", "N1")
    assert ac["sources"] == ["opensky", "adsbfi"] and ac["position_feed"] == "opensky"
    assert ac["position_conflict"] is False


def test_each_feeds_own_clock_decides_the_age():
    # The older poll's record says "1 s ago", but that poll was 30 s ago.
    old = FeedReport("adsblol", NOW - 30, [_ac(seen_pos=1, lat=18.0, seen=0.5)])
    new = FeedReport("adsbfi", NOW, [_ac(seen_pos=5, lat=18.1)])
    assert _fuse(old, new)["a1b2c3"]["lat"] == 18.1
    alone = _fuse(old)["a1b2c3"]
    assert alone["seen_pos"] == 31 and alone["seen"] == 30.5


def test_movement_is_not_filled_from_an_old_report_but_identity_is():
    old = FeedReport("opensky", NOW, [_ac(seen_pos=60, gs=400, squawk="7000", t="B738")])
    new = FeedReport("adsbfi", NOW, [_ac(seen_pos=1)])
    ac = _fuse(old, new)["a1b2c3"]
    assert "gs" not in ac and "squawk" not in ac and ac["t"] == "B738"


def test_non_icao_addresses_never_merge_with_the_real_airframe():
    merged = _fuse(FeedReport("adsbfi", NOW, [_ac("a1b2c3"), _ac("~a1b2c3", lat=17.9, type="tisb_other")]))
    assert set(merged) == {"a1b2c3", "~a1b2c3"}
    assert readsb_to_state(merged["~a1b2c3"], NOW, provider="adsbfi").icao24 == "~a1b2c3"


def test_impossible_positions_are_flagged_and_still_shown():
    a = FeedReport("adsbfi", NOW, [_ac(seen_pos=1, lat=18.2)])
    b = FeedReport("opensky", NOW, [_ac(seen_pos=3, lat=20.2)])
    assert _fuse(a, b)["a1b2c3"]["position_conflict"] is True
    # 500 kt for 60 s is 8 NM: a normal difference between two polls.
    assert not conflicts(18.0, -66.0, NOW, 18.0 + 8 / 60, -66.0, NOW - 60)


def test_old_and_positionless_records_are_left_out():
    report = FeedReport("adsbfi", NOW, [_ac(seen_pos=500), {"hex": "c0ffee", "seen": 1}, _ac("abcdef", seen_pos=None)])
    assert _fuse(report) == {}
