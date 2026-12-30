"""OceanWatcher endpoints for the /ocean map (docs/OCEAN_WATCHER.md).

Relays last known vessel positions and single-vessel tracks. Upstream failures
are reported in-band, as on the live airspace map. Nothing is stored, and nothing
here reaches the federation export: vessel identity stays in this application
(ADR-0008).
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from server.backend.feed_envelope import log_safe, now_iso, required_bbox, unavailable
from skywatcher.ocean import config
from skywatcher.ocean.models import InvalidPosition, normalize_mmsi
from skywatcher.ocean.providers.base import (
    OceanProvider,
    OceanProviderError,
    RateLimited,
    VesselNotFound,
)
from skywatcher.ocean.providers.openwaters import DEFAULT_ATTRIBUTION, OpenWatersProvider

router = APIRouter(prefix="/api/ocean", tags=["ocean"])
logger = logging.getLogger(__name__)

VESSELS_FEED = "ocean.vessels"
TRACK_FEED = "ocean.track"
COVERAGE_NOTE = (
    "Last known positions of vessels that transmit AIS and were received. "
    "A vessel that is not shown may still be there. Not for navigation."
)

_PROVIDER: OceanProvider | None = None


def get_ocean_provider() -> OceanProvider:
    global _PROVIDER
    if _PROVIDER is None:
        _PROVIDER = OpenWatersProvider()
    return _PROVIDER


Provider = Annotated[OceanProvider, Depends(get_ocean_provider)]


def _source(attribution: list[str] | None = None) -> dict[str, Any]:
    return {
        "provider": "Open Waters",
        "url": "https://openwaters.io/ais/",
        "terms_url": "https://openwaters.io/terms/",
        "use": "non-commercial",
        "attribution": attribution or [DEFAULT_ATTRIBUTION],
        "persisted": False,
    }


def _failure(feed: str, exc: OceanProviderError, **extra: Any) -> dict[str, Any]:
    logger.warning("ocean feed %s unavailable: %s", feed, log_safe(exc))
    if isinstance(exc, VesselNotFound):
        reason = "Open Waters has no record of this vessel."
    elif isinstance(exc, RateLimited):
        reason = "The Open Waters request limit was reached; the next refresh will try again."
    else:
        reason = "Open Waters could not be reached or returned an error; details are in the backend log."
    return unavailable(feed, reason, _source(), **extra)


@router.get("/status")
def ocean_status() -> dict[str, Any]:
    """Configuration only: this never contacts the upstream."""

    return {
        "generated_at_utc": now_iso(),
        "component": "ocean",
        "domain_path": "WATER.MARITIME",
        "network_required": True,
        "default_bbox": list(config.DEFAULT_BBOX),
        "cache_ttl_s": config.CACHE_TTL_S,
        "max_track_hours": config.MAX_TRACK_HOURS,
        "coverage_note": COVERAGE_NOTE,
        "source": _source(),
        "policy": {
            "persisted": False,
            "operational_use_allowed": False,
            "vessel_identity_exported": False,
            "upstream_errors_in_band": True,
        },
    }


@router.get("/vessels")
def ocean_vessels(
    provider: Provider,
    bbox: str | None = Query(None, description="west,south,east,north; omit for Puerto Rico waters"),
) -> dict[str, Any]:
    box = required_bbox(bbox) if bbox is not None else list(config.DEFAULT_BBOX)
    west, south, east, north = box
    if not 0 < (east - west) * (north - south) <= config.MAX_AREA_SQ_DEG:
        raise HTTPException(status_code=422, detail="bbox must cover more than 0 and at most 100 square degrees")
    try:
        result = provider.fetch_vessels(box)
    except OceanProviderError as exc:
        return _failure(VESSELS_FEED, exc, bbox=box, count=0, vessels=[])
    vessels = result["vessels"]
    reason = None
    if result["truncated"]:
        reason = "Open Waters shortened this list; some stationary vessels are missing."
    elif not vessels:
        reason = "No vessel positions were received in this area."
    return {
        "feed": VESSELS_FEED,
        "status": "available" if vessels else "empty",
        "reason": reason,
        "fetched_at_utc": now_iso(),
        "bbox": box,
        "count": len(vessels),
        "rejected": result["rejected"],
        "truncated": result["truncated"],
        "coverage_note": COVERAGE_NOTE,
        "vessels": vessels,
        "source": _source(result["attribution"]),
    }


@router.get("/vessels/{mmsi}/track")
def ocean_vessel_track(
    provider: Provider,
    mmsi: str,
    hours: int = Query(24, ge=1, le=config.MAX_TRACK_HOURS, description="Hours back from now"),
) -> dict[str, Any]:
    try:
        vessel = normalize_mmsi(mmsi)
    except InvalidPosition as exc:
        raise HTTPException(status_code=422, detail="mmsi must be up to nine digits") from exc
    try:
        result = provider.fetch_track(vessel, hours)
    except OceanProviderError as exc:
        return _failure(TRACK_FEED, exc, mmsi=vessel, hours=hours, count=0, points=[])
    points = result["points"]
    return {
        "feed": TRACK_FEED,
        "status": "available" if points else "empty",
        "reason": None if points else "No positions were received from this vessel in this period.",
        "fetched_at_utc": now_iso(),
        "mmsi": vessel,
        "hours": hours,
        "count": len(points),
        "points": points,
        "source": _source(result["attribution"]),
    }
