from skywatcher.fusion import cross_domain_overlap
from skywatcher.fusion.cross_domain_overlap import find_cross_domain_overlaps


def test_find_cross_domain_overlaps_emits_non_operational_candidate():
    air = [{
        "event_id": "air_1",
        "observed_at": "2026-01-01T12:00:00+00:00",
        "lat": 18.45,
        "lon": -66.09,
        "corridor_id": "sj_corridor",
        "tactical_public_tracking": False,
    }]
    context = [{
        "record_id": "ctx_1",
        "observed_at": "2026-01-01T12:30:00+00:00",
        "lat": 18.46,
        "lon": -66.10,
        "corridor_id": "sj_corridor",
        "operational_use_allowed": False,
    }]

    overlaps = find_cross_domain_overlaps(air, context)

    assert len(overlaps) == 1
    assert overlaps[0]["air_event_ids"] == ["air_1"]
    assert overlaps[0]["maritime_record_ids"] == ["ctx_1"]
    assert "not an operational cue" in overlaps[0]["explanation"]


def test_find_cross_domain_overlaps_suppresses_operational_context():
    overlaps = find_cross_domain_overlaps(
        [{"event_id": "air_1", "observed_at": "2026-01-01T12:00:00+00:00", "lat": 18.45, "lon": -66.09, "tactical_public_tracking": False}],
        [{"record_id": "ctx_1", "observed_at": "2026-01-01T12:00:00+00:00", "lat": 18.45, "lon": -66.09, "operational_use_allowed": True}],
    )

    assert overlaps == []


def _air(**extra):
    return {"event_id": "air_1", "observed_at": "2026-01-01T12:00:00Z", "lat": 18.45, "lon": -66.09,
            "tactical_public_tracking": False, **extra}


def _ctx(**extra):
    return {"record_id": "ctx_1", "observed_at": "2026-01-01T12:00:00Z", "lat": 18.45, "lon": -66.09,
            "operational_use_allowed": False, **extra}


def test_default_confidence_cutoff_rejects_a_barely_eligible_pair():
    # 59 of 60 minutes and about 24.5 of 25 km apart, with no shared corridor.
    weak = _ctx(observed_at="2026-01-01T12:59:00Z", lat=18.45 + 24.5 / 111.195)

    assert find_cross_domain_overlaps([_air()], [weak]) == []
    kept = find_cross_domain_overlaps([_air()], [weak], min_confidence=0.0)
    assert len(kept) == 1
    assert 0.0 <= kept[0]["confidence"] < 0.40


def test_confidence_spans_zero_to_one():
    best = find_cross_domain_overlaps([_air(corridor_id="sj")], [_ctx(corridor_id="sj")])

    assert best[0]["confidence"] == 1.0


def test_results_keep_input_order_and_match_a_full_pairwise_scan():
    air = [_air(event_id=f"a{i}", observed_at=f"2026-01-01T{h:02d}:00:00Z") for i, h in enumerate((15, 3, 9))]
    ctx = [_ctx(record_id=f"c{i}", observed_at=f"2026-01-01T{h:02d}:{m:02d}:00Z")
           for i, (h, m) in enumerate(((9, 30), (3, 0), (15, 59), (2, 0), (8, 0), (16, 1), (15, 0)))]

    pairs = [(o["air_event_ids"][0], o["maritime_record_ids"][0])
             for o in find_cross_domain_overlaps(air, ctx, min_confidence=0.0)]

    # The window is inclusive: 02:00 and 08:00 are exactly 60 minutes away; 16:01 is 61.
    assert pairs == [("a0", "c2"), ("a0", "c6"), ("a1", "c1"), ("a1", "c3"), ("a2", "c0"), ("a2", "c4")]


def test_each_record_time_is_parsed_once(monkeypatch):
    # The pairwise version parsed every context time again for every air event.
    calls = []
    real = cross_domain_overlap._parse_time
    monkeypatch.setattr(cross_domain_overlap, "_parse_time", lambda value: calls.append(value) or real(value))

    find_cross_domain_overlaps([_air(event_id=f"a{i}") for i in range(20)], [_ctx(record_id=f"c{i}") for i in range(30)])

    assert len(calls) == 50
