"""Historical baseline analytics for Skywatcher sensor fusion records."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from statistics import mean, pstdev


def _key(record: Mapping[str, object]) -> tuple[str, str]:
    corridor = str(record.get("corridor_id") or "unassigned")
    domain = str(record.get("domain") or record.get("source_domain") or "context")
    return corridor, domain


def _window_days(records: Sequence[Mapping[str, object]]) -> int | None:
    """UTC calendar days from the first to the last record, or None if any has no usable time.

    The span is taken over the whole input rather than one corridor: a corridor
    that was quiet for nine of ten days was still observed for ten.
    """

    days = []
    for record in records:
        try:
            when = datetime.fromisoformat(str(record.get("observed_at")).replace("Z", "+00:00"))
        except ValueError:
            return None
        if when.tzinfo is not None:
            when = when.astimezone(timezone.utc)
        days.append(when.date())
    return (max(days) - min(days)).days + 1 if days else None


def build_historical_baselines(
    records: Iterable[Mapping[str, object]], *, window_days: float | None = None
) -> list[dict[str, object]]:
    """Build aggregate historical baselines by corridor and domain.

    Baselines are statistical summaries for analytical review. They are not live
    tracking surfaces and do not emit operational recommendations.

    ``window_days`` is how long the source was observed. Pass it when known: the
    span derived from the records misses quiet days before the first record and
    after the last. ``daily_rate`` is None when no span can be established.
    """

    if window_days is not None and window_days <= 0:
        raise ValueError("window_days must be greater than zero")
    records = list(records)
    span = window_days if window_days is not None else _window_days(records)

    groups: dict[tuple[str, str], list[Mapping[str, object]]] = defaultdict(list)
    for record in records:
        groups[_key(record)].append(record)

    baselines: list[dict[str, object]] = []
    for (corridor_id, domain), items in sorted(groups.items()):
        confidence_values = [float(item.get("confidence", 0.0)) for item in items]
        count_values = [float(item.get("event_count", 1.0)) for item in items]
        baseline_count = sum(count_values)
        confidence_mean = mean(confidence_values) if confidence_values else 0.0
        count_stddev = pstdev(count_values) if len(count_values) > 1 else 0.0
        baselines.append({
            "corridor_id": corridor_id,
            "domain": domain,
            "historical_count": int(baseline_count) if baseline_count.is_integer() else round(baseline_count, 3),
            "window_days": span,
            "daily_rate": round(baseline_count / span, 6) if span else None,
            "mean_confidence": round(confidence_mean, 3),
            "count_stddev": round(count_stddev, 3),
            "baseline_type": "historical_aggregate",
            "operator_use": "review_context_only",
            "live_tracking": False,
        })
    return baselines


def index_baselines(baselines: Iterable[Mapping[str, object]]) -> dict[tuple[str, str], Mapping[str, object]]:
    """Index historical baselines by corridor/domain."""

    return {(str(item.get("corridor_id")), str(item.get("domain"))): item for item in baselines}
