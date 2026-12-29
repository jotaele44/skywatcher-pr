"""Combine what several ADS-B feeds say about the same aircraft.

Pure functions, no I/O. The rules:

* one record per address. ``~`` addresses are not ICAO ones and never merge with
  the airframe that owns the same six digits;
* the freshest position wins, whole: position, altitude, speed and heading come
  from one report, never averaged across feeds;
* other reports fill only what the winner lacks. Identity (callsign,
  registration, type, flags) may come from any report still held; movement only
  from one measured within ``DYNAMIC_FILL_S`` of the winner;
* two reports no aircraft could have flown between are flagged
  ``position_conflict``. The freshest one is still shown; nothing is hidden.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from .providers.readsb_v2 import haversine_nm

DYNAMIC_FILL_S = 15.0
# Position timing differs between networks by seconds; 2 NM covers that at jet speed.
CONFLICT_SLACK_NM = 2.0
CONFLICT_SPEED_KT = 1500.0
CONFLICT_WINDOW_S = 120.0

IDENTITY_FIELDS = (
    "flight", "r", "t", "desc", "ownOp", "year", "category", "dbFlags", "origin_country",
)
DYNAMIC_FIELDS = (
    "alt_baro", "alt_geom", "gs", "track", "true_heading", "mag_heading", "baro_rate", "geom_rate",
    "squawk", "emergency", "type",
)


@dataclass(frozen=True)
class FeedReport:
    """One answer from one feed: its records and the feed's own clock."""

    feed: str
    now_s: float
    aircraft: list[dict[str, Any]] = field(default_factory=list)


def position_time(record: dict[str, Any], now_s: float) -> float | None:
    seen_pos = record.get("seen_pos")
    if not isinstance(seen_pos, (int, float)) or record.get("lat") is None or record.get("lon") is None:
        return None
    return now_s - float(seen_pos)


def conflicts(lat1: float, lon1: float, t1: float, lat2: float, lon2: float, t2: float) -> bool:
    gap_s = abs(t1 - t2)
    if gap_s > CONFLICT_WINDOW_S:
        return False
    reachable_nm = CONFLICT_SLACK_NM + CONFLICT_SPEED_KT * gap_s / 3600
    return haversine_nm(lat1, lon1, lat2, lon2) > reachable_nm


def _missing(value: Any) -> bool:
    return value is None or value == ""


def fuse(reports: Iterable[FeedReport], now_s: float, *, max_age_s: float) -> list[dict[str, Any]]:
    """One readsb-shaped record per address, positions no older than ``max_age_s``.

    Added keys: ``sources`` (feeds that reported it, freshest first),
    ``position_feed`` (whose position it is), ``position_conflict``.
    ``seen_pos`` and ``seen`` are rebased to ``now_s``.
    """

    by_hex: dict[str, list[tuple[float, str, dict[str, Any]]]] = {}
    for report in reports:
        for record in report.aircraft:
            when = position_time(record, report.now_s)
            hex_id = str(record.get("hex") or "").strip().lower()
            if when is None or not hex_id or now_s - when > max_age_s:
                continue
            if isinstance(record.get("seen"), (int, float)):
                record = {**record, "seen": round(max(0.0, now_s - report.now_s + record["seen"]), 3)}
            by_hex.setdefault(hex_id, []).append((when, report.feed, record))

    fused = []
    for hex_id, held in by_hex.items():
        held.sort(key=lambda item: -item[0])
        when, feed, best = held[0]
        merged = {**best, "hex": hex_id, "seen_pos": round(max(0.0, now_s - when), 3)}
        conflict = False
        for other_when, _other_feed, other in held[1:]:
            fill = IDENTITY_FIELDS + (DYNAMIC_FIELDS if when - other_when <= DYNAMIC_FILL_S else ())
            for key in fill:
                if _missing(merged.get(key)) and not _missing(other.get(key)):
                    merged[key] = other[key]
            conflict = conflict or conflicts(
                best["lat"], best["lon"], when, other["lat"], other["lon"], other_when
            )
        merged["sources"] = list(dict.fromkeys(item[1] for item in held))
        merged["position_feed"] = feed
        merged["position_conflict"] = conflict
        fused.append(merged)
    fused.sort(key=lambda record: record["hex"])
    return fused
