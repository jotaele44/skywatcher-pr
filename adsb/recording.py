"""Read the recorder's database back for the timeline and playback on /live.

Read-only: it opens the file in SQLite's ``mode=ro`` and never migrates it. What
it answers is "what was recorded" and, from ``adsb_collection_log``, "when was
anything being recorded at all", so an empty stretch is never mistaken for an
empty sky.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

FT_PER_M = 1 / 0.3048
KT_PER_MPS = 3600 / 1852

# The log moves ``ended_at`` forward once a minute, so a stretch that is still
# running, or a quick restart, looks up to this much shorter than it is.
JOIN_GAP_S = 150
# How long a stored position stands for its aircraft: steady flight is stored every
# 30 s, a parked aircraft every 15 minutes.
VALID_S = {"air": 90, "ground": 960}
FRAME_S = 10
BUCKET_S = 900
MAX_ROWS = 60_000

FIELDS = [
    "hex", "lat", "lon", "alt_baro", "gs", "source_type", "flight", "squawk",
    "t", "track", "r", "type_code", "dbFlags", "sources", "baro_rate", "alt_geom",
]


# What a caller may show; the error itself belongs in the log only.
UNREADABLE = "The recording could not be read; details are in the backend log."


class RecordingUnavailable(RuntimeError):
    """The database exists but could not be read; the cause has the details."""


def _query(db_path: Path, sql: str, params: tuple[Any, ...]) -> list[sqlite3.Row]:
    if not Path(db_path).is_file():
        return []
    try:
        with closing(sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True, timeout=5.0)) as conn:
            conn.row_factory = sqlite3.Row
            return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError as exc:
        # A database from before the recorder existed has nothing recorded.
        if "no such table" in str(exc) or "no such column" in str(exc):
            return []
        raise RecordingUnavailable(UNREADABLE) from exc
    except sqlite3.DatabaseError as exc:
        raise RecordingUnavailable(UNREADABLE) from exc


def stretches(db_path: Path, start: float, end: float) -> list[tuple[int, int]]:
    """When the recorder was running inside ``[start, end]``, joined over restarts."""

    rows = _query(
        db_path,
        "SELECT started_at, ended_at FROM adsb_collection_log "
        "WHERE source = 'recorder' AND state = 'up' AND ended_at >= ? AND started_at <= ? ORDER BY started_at",
        (int(start) - JOIN_GAP_S, int(end) + JOIN_GAP_S),
    )
    joined: list[tuple[int, int]] = []
    for row in rows:
        first, last = int(row["started_at"]), int(row["ended_at"])
        if joined and first - joined[-1][1] <= JOIN_GAP_S:
            joined[-1] = (joined[-1][0], max(joined[-1][1], last))
        else:
            joined.append((first, last))
    return [(max(first, int(start)), min(last, int(end))) for first, last in joined if last >= start and first <= end]


def activity(db_path: Path, start: float, end: float) -> dict[str, Any]:
    """Positions and distinct aircraft per quarter hour, and the recorded stretches."""

    rows = _query(
        db_path,
        "SELECT CAST((time_position - ?) / ? AS INTEGER) AS bucket, COUNT(*) AS positions, "
        "COUNT(DISTINCT icao24) AS aircraft FROM adsb_state_vectors "
        "WHERE time_position >= ? AND time_position < ? AND latitude IS NOT NULL GROUP BY bucket",
        (int(start), BUCKET_S, int(start), int(end)),
    )
    counted = {int(row["bucket"]): row for row in rows}
    recorded = stretches(db_path, start, end)
    buckets = []
    for index in range(int((end - start) // BUCKET_S)):
        first = int(start) + index * BUCKET_S
        seconds = sum(max(0, min(last, first + BUCKET_S) - max(begin, first)) for begin, last in recorded)
        row = counted.get(index)
        buckets.append({
            "t": first,
            "positions": int(row["positions"]) if row else 0,
            "aircraft": int(row["aircraft"]) if row else 0,
            "recorded_s": seconds,
        })
    return {"bucket_s": BUCKET_S, "buckets": buckets, "stretches": [list(item) for item in recorded]}


def _feet(meters: float | None) -> int | None:
    return None if meters is None else round(meters * FT_PER_M / 25) * 25


def _aircraft_row(row: sqlite3.Row) -> list[Any]:
    speed, climb = row["velocity_mps"], row["vertical_rate_mps"]
    return [
        row["icao24"], row["latitude"], row["longitude"],
        "ground" if row["on_ground"] else _feet(row["baro_altitude_m"]),
        None if speed is None else round(speed * KT_PER_MPS, 1),
        row["source_type"], row["callsign"], row["squawk"], row["time_position"], row["true_track_deg"],
        row["registration"], row["aircraft_type"], row["db_flags"],
        [name for name in (row["sources"] or row["provider"] or "").split(",") if name],
        None if climb is None else round(climb * FT_PER_M * 60), _feet(row["geo_altitude_m"]),
    ]


def frames(db_path: Path, bbox: list[float], start: float, end: float) -> dict[str, Any]:
    """Recorded positions as playback frames, ``FRAME_S`` apart.

    The first frame holds every aircraft whose newest position still stands for it
    (``VALID_S``); the others hold what arrived since the frame before. Each row
    carries its own position time, so age stays visible.
    """

    west, south, east, north = bbox[:4]
    lon_test = "longitude BETWEEN ? AND ?" if west <= east else "(longitude >= ? OR longitude <= ?)"
    where = f"time_position >= ? AND time_position <= ? AND latitude BETWEEN ? AND ? AND {lon_test}"
    params = (int(start) - VALID_S["ground"], int(end), south, north, west, east)
    counted = _query(db_path, f"SELECT COUNT(*) AS n FROM adsb_state_vectors WHERE {where}", params)
    total = int(counted[0]["n"]) if counted else 0
    step = max(1, -(-total // MAX_ROWS))
    # Thinned per aircraft, and always keeping its last point: none disappears.
    rows = _query(
        db_path,
        "SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY icao24 ORDER BY time_position DESC) AS n "
        f"FROM adsb_state_vectors WHERE {where}) WHERE (n - 1) % ? = 0 ORDER BY time_position",
        (*params, step),
    )
    first: dict[str, sqlite3.Row] = {}
    later: dict[int, dict[str, sqlite3.Row]] = {}
    for row in rows:
        if row["time_position"] <= start:
            first[row["icao24"]] = row
        else:
            slot = int((row["time_position"] - start + FRAME_S - 1e-6) // FRAME_S)
            later.setdefault(slot, {})[row["icao24"]] = row
    first = {
        key: row for key, row in first.items()
        if start - row["time_position"] <= VALID_S["ground" if row["on_ground"] else "air"]
    }
    out: list[dict[str, Any]] = []
    last_slot = int((end - start) // FRAME_S)
    for slot in range(last_slot + 1):
        current = first if slot == 0 else later.get(slot, {})
        out.append({
            "t": start + slot * FRAME_S,
            "interval_s": FRAME_S,
            "aircraft": [_aircraft_row(row) for row in current.values()],
        })
    licenses = sorted({row["license"] for row in rows if row["license"]})
    feeds = sorted({name for row in rows for name in (row["sources"] or row["provider"] or "").split(",") if name})
    return {
        "frames": out,
        "positions": total,
        "one_in": step,
        "valid_s": VALID_S,
        "licenses": licenses,
        "feeds": feeds,
    }
