"""Historical/batch cross-domain overlap scoring for aggregate review."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from hashlib import sha1

from skywatcher.fusion.coastal_corridor_index import haversine_km

# Relative weight of each piece of evidence. They sum to 1, so a pair that only
# just meets the time and distance limits scores near 0 and min_confidence can
# reject it. The proportions (25 : 15 : 15) are the ones this module has always
# used; earlier versions added a constant 0.45, which put every eligible pair
# above the default cutoff. The ranking of pairs is unchanged. These are
# unvalidated review weights, not a measured probability.
_CORRIDOR_WEIGHT = 25 / 55
_TIME_WEIGHT = 15 / 55
_DISTANCE_WEIGHT = 15 / 55


def _parse_time(value: object) -> datetime:
    text = str(value).replace("Z", "+00:00")
    return datetime.fromisoformat(text)


def _record_id(record: Mapping[str, object]) -> str:
    return str(record.get("record_id") or record.get("event_id") or "unknown")


def find_cross_domain_overlaps(
    air_events: Sequence[Mapping[str, object]],
    context_records: Sequence[Mapping[str, object]],
    *,
    max_minutes: float = 60.0,
    max_distance_km: float = 25.0,
    min_confidence: float = 0.40,
) -> list[dict[str, object]]:
    """Find aggregate overlaps between air events and historical coastal context.

    This emits analytical review candidates only. Any context record marked as
    operational-use-allowed is ignored.
    """

    # Sorted once by time, so each air event only meets the records in its window.
    eligible = sorted(
        ((_parse_time(ctx["observed_at"]), index, ctx)
         for index, ctx in enumerate(context_records) if ctx.get("operational_use_allowed") is False),
        key=lambda item: item[:2],
    )
    times = [item[0] for item in eligible]
    window = timedelta(minutes=max_minutes)

    overlaps: list[dict[str, object]] = []
    for air in air_events:
        if air.get("tactical_public_tracking") is not False:
            continue
        air_time = _parse_time(air["observed_at"])
        nearby = eligible[bisect_left(times, air_time - window):bisect_right(times, air_time + window)]
        for ctx_time, _, ctx in sorted(nearby, key=lambda item: item[1]):
            minutes = abs((air_time - ctx_time).total_seconds()) / 60.0
            distance = haversine_km(float(air["lat"]), float(air["lon"]), float(ctx["lat"]), float(ctx["lon"]))
            if distance > max_distance_km:
                continue
            corridor_match = air.get("corridor_id") and air.get("corridor_id") == ctx.get("corridor_id")
            time_closeness = 1 - minutes / max_minutes if max_minutes > 0 else 1.0
            distance_closeness = 1 - distance / max_distance_km if max_distance_km > 0 else 1.0
            confidence = (
                (_CORRIDOR_WEIGHT if corridor_match else 0.0)
                + _TIME_WEIGHT * time_closeness
                + _DISTANCE_WEIGHT * distance_closeness
            )
            confidence = round(max(0.0, min(1.0, confidence)), 3)
            if confidence < min_confidence:
                continue
            seed = "|".join([_record_id(air), _record_id(ctx), str(minutes), str(distance)])
            overlaps.append({
                "overlap_id": "overlap_" + sha1(seed.encode("utf-8")).hexdigest()[:16],
                "air_event_ids": [_record_id(air)],
                "maritime_record_ids": [_record_id(ctx)],
                "corridor_id": air.get("corridor_id") or ctx.get("corridor_id"),
                "time_window_minutes": round(minutes, 3),
                "distance_km": round(distance, 3),
                "confidence": confidence,
                "explanation": "Aggregate historical/batch spatial-temporal overlap; not an operational cue.",
            })
    return overlaps
