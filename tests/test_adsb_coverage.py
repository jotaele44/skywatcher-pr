"""Coverage report arithmetic (scripts/adsb_coverage.py)."""

from scripts.adsb_coverage import summarize


def _ac(alt, age=1.0):
    return {"alt_baro": alt, "seen_pos": age}


def test_shares_and_unique_aircraft_per_feed():
    samples = [
        {"a": {"1": _ac(5000), "2": _ac(30000, 3.0), "3": _ac("ground")}, "b": {"2": _ac(30000), "4": _ac(None)}},
        {"a": {"1": _ac(5000)}},  # b did not answer: its averages ignore this sample
    ]
    rows = {row["feed"]: row for row in summarize(samples)}
    assert rows["a"] == {"feed": "a", "samples": 2, "aircraft_mean": 2, "share_of_all_pct": 87.5, "only_here_mean": 2,
                         "below_10000ft_pct": 75.0, "median_position_age_s": 1.0}
    assert (rows["b"]["samples"], rows["b"]["only_here_mean"], rows["b"]["share_of_all_pct"]) == (1, 1, 50.0)


def test_a_single_feed_has_no_unique_count():
    (row,) = summarize([{"a": {"1": _ac(5000)}}])
    assert row["only_here_mean"] is None
