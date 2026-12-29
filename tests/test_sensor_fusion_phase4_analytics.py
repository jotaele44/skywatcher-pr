import pytest

from scripts.build_sensor_fusion_visualization import build_visualization_payload
from scripts.export_sensor_fusion_thehub import build_thehub_export
from skywatcher.fusion.anomaly_scoring import score_against_historical_baselines
from skywatcher.fusion.historical_baselines import build_historical_baselines, index_baselines


def test_build_historical_baselines_groups_records_by_corridor_and_domain():
    baselines = build_historical_baselines([
        {"corridor_id": "sj_corridor", "domain": "air", "confidence": 0.8},
        {"corridor_id": "sj_corridor", "domain": "air", "confidence": 0.6},
        {"corridor_id": "sj_corridor", "domain": "context", "confidence": 0.9},
    ])

    assert len(baselines) == 2
    air = index_baselines(baselines)[("sj_corridor", "air")]
    assert air["historical_count"] == 2
    assert air["mean_confidence"] == 0.7
    assert air["operator_use"] == "review_context_only"
    assert air["live_tracking"] is False


def test_score_against_historical_baselines_emits_review_only_anomalies():
    current = [
        {"corridor_id": "sj_corridor", "domain": "air", "event_count": 4, "confidence": 0.9},
        {"corridor_id": "ponce_corridor", "domain": "context", "event_count": 1, "confidence": 0.1},
    ]
    historical = [
        {"corridor_id": "sj_corridor", "domain": "air", "historical_count": 2},
        {"corridor_id": "ponce_corridor", "domain": "context", "historical_count": 1},
    ]

    anomalies = score_against_historical_baselines(current, historical)

    assert len(anomalies) == 1
    assert anomalies[0]["corridor_id"] == "sj_corridor"
    assert anomalies[0]["review_band"] in {"moderate_review", "high_review"}
    assert anomalies[0]["operator_action"] == "review_context_only"
    assert anomalies[0]["live_tracking"] is False
    assert anomalies[0]["operational_cueing"] is False


def test_thehub_export_preserves_context_only_contract():
    payload = build_thehub_export(
        {"anomaly_count": 2},
        {"dashboard": "sensor_fusion_context", "metrics": {"overlap_count": 3}, "review_bands": {"high_review": 1}},
    )

    assert payload["producer"] == "skywatcher-pr"
    assert payload["consumer"] == "thehub-pr"
    assert payload["export_contract"] == "sensor_fusion_analytics_v1"
    assert payload["live_tracking"] is False
    assert payload["operational_cueing"] is False
    assert payload["operator_action"] == "review_context_only"
    assert payload["guardrails"] == {
        "context_only": True,
        "public_live_tracking": False,
        "operational_cueing": False,
    }


def test_visualization_payload_counts_review_bands_and_corridors():
    payload = build_visualization_payload({
        "anomalies": [
            {"review_band": "high_review", "corridor_id": "sj_corridor"},
            {"review_band": "high_review", "corridor_id": "sj_corridor"},
            {"review_band": "moderate_review", "corridor_id": "ponce_corridor"},
        ]
    })

    assert payload["dashboard"] == "sensor_fusion_analytics"
    assert payload["live_tracking"] is False
    assert payload["operator_action"] == "review_context_only"
    assert payload["charts"]["review_bands"] == [
        {"band": "high_review", "count": 2},
        {"band": "moderate_review", "count": 1},
    ]
    assert payload["charts"]["corridor_counts"] == [
        {"corridor_id": "ponce_corridor", "count": 1},
        {"corridor_id": "sj_corridor", "count": 2},
    ]


def _daily(days, per_day, start=1, **extra):
    return [
        {"corridor_id": "sj_corridor", "domain": "maritime", "confidence": 1.0,
         "observed_at": f"2026-09-{start + day:02d}T{hour:02d}:00:00Z", **extra}
        for day in range(days) for hour in range(per_day)
    ]


def test_one_day_is_not_anomalous_against_a_month_at_the_same_daily_rate():
    month = build_historical_baselines(_daily(28, 4))
    today = build_historical_baselines(_daily(1, 4, start=29))

    assert month[0]["window_days"] == 28
    assert month[0]["daily_rate"] == 4.0
    assert score_against_historical_baselines(today, month) == []


def test_a_tripled_daily_rate_is_anomalous_and_says_what_was_compared():
    month = build_historical_baselines(_daily(28, 4))
    today = build_historical_baselines(_daily(1, 12, start=29))

    (row,) = score_against_historical_baselines(today, month)

    assert row["ratio"] == 3.0
    assert row["ratio_basis"] == "daily_rate"
    assert row["current_count"] == 12


def test_window_covers_quiet_days_of_the_whole_input_not_only_days_with_events():
    records = [*_daily(10, 1), {**_daily(1, 1)[0], "corridor_id": "ponce_corridor"}]

    ponce = index_baselines(build_historical_baselines(records))[("ponce_corridor", "maritime")]

    assert ponce["window_days"] == 10
    assert ponce["daily_rate"] == 0.1


def test_unknown_span_is_reported_and_compared_as_raw_counts():
    records = _daily(3, 1) + [{"corridor_id": "sj_corridor", "domain": "maritime", "confidence": 1.0}]
    (baseline,) = build_historical_baselines(records)
    assert baseline["window_days"] is None
    assert baseline["daily_rate"] is None

    (row,) = score_against_historical_baselines(
        [{"corridor_id": "sj_corridor", "domain": "maritime", "event_count": 40, "confidence": 1.0}], [baseline]
    )
    assert row["ratio_basis"] == "raw_count"


def test_explicit_window_overrides_the_derived_span():
    (baseline,) = build_historical_baselines(_daily(2, 5), window_days=10)
    assert baseline["window_days"] == 10
    assert baseline["daily_rate"] == 1.0
    with pytest.raises(ValueError):
        build_historical_baselines([], window_days=0)
