"""Vessel history for the /ocean page: NOAA days imported to this computer.

  GET    /api/ocean/history/status                  imported days, import queue, storage
  GET    /api/ocean/history/available?year=2026     days NOAA has published, with sizes
  GET    /api/ocean/history/days/{day}/vessels      each vessel's last position up to a time
  GET    /api/ocean/history/vessels/{mmsi}/track    one vessel over imported days
  GET    /api/ocean/history/corridors?day=...       vessels per corridor against the other days
  POST   /api/ocean/history/imports                 {start, end}: queue days
  POST   /api/ocean/history/imports/cancel          stop everything queued or running
  DELETE /api/ocean/history/days/{day}              remove an imported day

Only ``/available`` and an import contact NOAA. Reads never create the database.
The writes sit behind the app's write guard: main.py binds
:func:`require_ocean_history_access` to it, and the database with
:func:`bind_ocean_history_db`. Nothing here reaches the federation export.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from server.backend.feed_envelope import log_safe, now_iso, unavailable
from skywatcher.fusion.coastal_corridor_index import DEFAULT_CORRIDORS, attach_corridor
from skywatcher.fusion.historical_baselines import build_historical_baselines, index_baselines
from skywatcher.ocean import config
from skywatcher.ocean.history_jobs import HistoryJobs
from skywatcher.ocean.marinecadastre import (
    ATTRIBUTION,
    ArchiveError,
    ArchiveIndex,
    archive_years,
    days_between,
)
from skywatcher.ocean.models import InvalidPosition, normalize_mmsi
from skywatcher.ocean.store import OUTSIDE, OceanStore

router = APIRouter(prefix="/api/ocean/history", tags=["ocean"])
logger = logging.getLogger(__name__)

# Fewer other days than this say too little to call a day unusual.
MIN_BASELINE_DAYS = 7
COVERAGE_NOTE = (
    "Vessels that transmitted AIS and were received by NOAA's shore stations. "
    "A vessel that is not shown may still have been there."
)
CORRIDOR_NAMES = {str(c["corridor_id"]): str(c["name"]) for c in DEFAULT_CORRIDORS} | {
    OUTSIDE: "Outside these corridors"
}

_database: Callable[[], Path] | None = None
_jobs: HistoryJobs | None = None
_jobs_lock = threading.Lock()
_index = ArchiveIndex()


def require_ocean_history_access() -> None:
    """Placeholder guard; fails closed until server/backend/main.py overrides it."""

    raise HTTPException(status_code=503, detail="Vessel history access is not configured")


def bind_ocean_history_db(provider: Callable[[], Path]) -> None:
    global _database
    _database = provider


def _corridor_of(lat: float, lon: float) -> str | None:
    found = attach_corridor({"lat": lat, "lon": lon})["corridor_id"]
    return None if found is None else str(found)


def get_history_jobs() -> HistoryJobs:
    """The import queue for the bound database, created on first use."""

    global _jobs
    if _database is None:
        raise HTTPException(status_code=503, detail="Vessel history storage is not configured")
    path = _database()
    with _jobs_lock:
        if _jobs is None or _jobs.store.path != path:
            _jobs = HistoryJobs(OceanStore(path), _corridor_of, [str(c["corridor_id"]) for c in DEFAULT_CORRIDORS])
        return _jobs


def _source() -> dict[str, Any]:
    return {
        "provider": "NOAA MarineCadastre",
        "url": "https://hub.marinecadastre.gov/pages/vesseltraffic",
        "attribution": [ATTRIBUTION],
        "persisted": True,
    }


class ImportRequest(BaseModel):
    start: date
    end: date


@router.get("/status")
def ocean_history_status() -> dict[str, Any]:
    store = get_history_jobs().store
    return {
        "generated_at_utc": now_iso(),
        "days": store.days(),
        "imports": store.imports(),
        "storage_bytes": store.size_bytes(),
        "first_year": config.MARINECADASTRE_FIRST_YEAR,
        "max_import_days": config.MAX_IMPORT_DAYS,
        "thin_minutes": config.THIN_MINUTES,
        "coverage_note": COVERAGE_NOTE,
        "source": _source(),
        "policy": {"operational_use_allowed": False, "vessel_identity_exported": False},
    }


@router.get("/available")
def ocean_history_available(year: int = Query(...)) -> dict[str, Any]:
    if year not in archive_years():
        raise HTTPException(status_code=422, detail="Files of this year cannot be imported.")
    try:
        days = _index.days(year)
    except ArchiveError as exc:
        logger.warning("ocean history listing unavailable: %s", log_safe(exc.__cause__ or exc))
        reason = "NOAA's list of published days could not be loaded; details are in the backend log."
        return unavailable("ocean.history.available", reason, _source(), year=year, days={})
    return {
        "feed": "ocean.history.available",
        "status": "available" if days else "empty",
        "reason": None if days else "NOAA has not published any day of this year.",
        "fetched_at_utc": now_iso(),
        "year": year,
        "days": days,
        "source": _source(),
    }


@router.post("/imports", status_code=202, dependencies=[Depends(require_ocean_history_access)])
def ocean_history_import(body: ImportRequest) -> dict[str, Any]:
    if body.end < body.start:
        raise HTTPException(status_code=422, detail="The end day is before the start day.")
    if body.start.year < config.MARINECADASTRE_FIRST_YEAR:
        raise HTTPException(status_code=422, detail=f"Days before {config.MARINECADASTRE_FIRST_YEAR} cannot be imported.")
    if body.end >= datetime.now(timezone.utc).date():
        raise HTTPException(status_code=422, detail="Only past days can be imported.")
    if (body.end - body.start).days >= config.MAX_IMPORT_DAYS:
        raise HTTPException(status_code=422, detail=f"At most {config.MAX_IMPORT_DAYS} days can be imported at once.")
    get_history_jobs().request(days_between(body.start, body.end))
    return ocean_history_status()


@router.post("/imports/cancel", dependencies=[Depends(require_ocean_history_access)])
def ocean_history_cancel() -> dict[str, Any]:
    get_history_jobs().cancel()
    return ocean_history_status()


@router.delete("/days/{day}", dependencies=[Depends(require_ocean_history_access)])
def ocean_history_remove(day: date) -> dict[str, Any]:
    if not get_history_jobs().store.remove_day(day):
        raise HTTPException(status_code=404, detail="This day is not imported.")
    return ocean_history_status()


@router.get("/days/{day}/vessels")
def ocean_history_vessels(
    day: date,
    until: int = Query(1440, ge=0, le=1440, description="Minute of the UTC day"),
    window: int = Query(1440, ge=1, le=1440, description="Minutes before it to look back"),
) -> dict[str, Any]:
    store = get_history_jobs().store
    receipt = store.day(day)
    if receipt is None:
        raise HTTPException(status_code=404, detail="This day is not imported.")
    vessels = store.positions_at(day, until, window)
    return {
        "day": day.isoformat(),
        "until": until,
        "window": window,
        "count": len(vessels),
        "vessels": vessels,
        "receipt": receipt,
        "coverage_note": COVERAGE_NOTE,
        "source": _source(),
    }


@router.get("/vessels/{mmsi}/track")
def ocean_history_track(mmsi: str, start: date, end: date) -> dict[str, Any]:
    try:
        vessel = normalize_mmsi(mmsi)
    except InvalidPosition as exc:
        raise HTTPException(status_code=422, detail="mmsi must be up to nine digits") from exc
    if not 0 <= (end - start).days < config.MAX_IMPORT_DAYS:
        raise HTTPException(status_code=422, detail=f"A track covers 1 to {config.MAX_IMPORT_DAYS} days.")
    points = get_history_jobs().store.track(vessel, start, end)
    return {
        "mmsi": vessel,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "count": len(points),
        "points": points,
        "source": _source(),
    }


@router.get("/corridors")
def ocean_history_corridors(day: date) -> dict[str, Any]:
    """Distinct vessels per corridor on one day, against every other imported day."""

    key = day.isoformat()
    rows = get_history_jobs().store.corridor_days()
    if not any(row["day"] == key for row in rows):
        raise HTTPException(status_code=404, detail="This day is not imported.")
    others = [row for row in rows if row["day"] != key]
    baseline_days = len({row["day"] for row in others})
    baselines = index_baselines(
        build_historical_baselines(
            [{"corridor_id": r["corridor_id"], "domain": "maritime", "event_count": r["vessels"]} for r in others],
            window_days=baseline_days or None,
        )
    )
    corridors = []
    for row in rows:
        if row["day"] != key:
            continue
        seen = [other["vessels"] for other in others if other["corridor_id"] == row["corridor_id"]]
        enough = baseline_days >= MIN_BASELINE_DAYS
        outside = "above" if seen and row["vessels"] > max(seen) else "below" if seen and row["vessels"] < min(seen) else None
        corridors.append({
            "corridor_id": row["corridor_id"],
            "name": CORRIDOR_NAMES.get(row["corridor_id"], row["corridor_id"]),
            "vessels": row["vessels"],
            "average": baselines.get((row["corridor_id"], "maritime"), {}).get("daily_rate"),
            "lowest": min(seen, default=None),
            "highest": max(seen, default=None),
            "outside_range": outside if enough else None,
        })
    order = list(CORRIDOR_NAMES)
    corridors.sort(key=lambda c: order.index(c["corridor_id"]) if c["corridor_id"] in order else len(order))
    return {
        "day": key,
        "baseline_days": baseline_days,
        "min_baseline_days": MIN_BASELINE_DAYS,
        "corridors": corridors,
        "operator_use": "review_context_only",
        "source": _source(),
    }
