"""Aggregate corridor attachment helpers for Puerto Rico analytical review."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import asin, cos, isfinite, radians, sin, sqrt

DEFAULT_CORRIDORS: tuple[dict[str, object], ...] = (
    {"corridor_id": "sj_corridor", "name": "San Juan regional corridor", "domain": "air_maritime", "center_lat": 18.456, "center_lon": -66.098, "radius_km": 25.0},
    {"corridor_id": "ceiba_vieques_corridor", "name": "Eastern Puerto Rico corridor", "domain": "air_maritime", "center_lat": 18.235, "center_lon": -65.620, "radius_km": 30.0},
    {"corridor_id": "ponce_corridor", "name": "South coast regional corridor", "domain": "air_maritime", "center_lat": 18.010, "center_lon": -66.615, "radius_km": 25.0},
    {"corridor_id": "mona_corridor", "name": "Mona Passage regional corridor", "domain": "air_maritime", "center_lat": 18.200, "center_lon": -67.950, "radius_km": 55.0},
)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_km = 6371.0088
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * radius_km * asin(sqrt(a))


def _coordinate(value: object, limit: float) -> float | None:
    """Return a usable coordinate, or None when it is missing, malformed or out of range."""

    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) and abs(number) <= limit else None


def attach_corridor(event: Mapping[str, object], corridors: Sequence[Mapping[str, object]] = DEFAULT_CORRIDORS) -> dict[str, object]:
    """Attach the aggregate corridor that contains an event-like record.

    Corridors have different radii, so the nearest centre is not always the
    corridor a point lies in: every corridor is tested, and the nearest of those
    that contain the point is attached. Outside all of them the distance to the
    nearest centre is still reported. A record without a usable position gets no
    corridor and no distance; it is never placed at latitude 0, longitude 0.
    """

    enriched = dict(event)
    enriched["corridor_id"] = None
    enriched["corridor_name"] = None
    enriched["corridor_distance_km"] = None
    lat = _coordinate(event.get("lat"), 90.0)
    lon = _coordinate(event.get("lon"), 180.0)
    if lat is None or lon is None or not corridors:
        return enriched

    measured = [
        (haversine_km(lat, lon, float(c["center_lat"]), float(c["center_lon"])), c)  # type: ignore[arg-type]
        for c in corridors
    ]
    containing = [pair for pair in measured if pair[0] <= float(pair[1]["radius_km"])]  # type: ignore[arg-type]
    distance, corridor = min(containing or measured, key=lambda pair: pair[0])
    enriched["corridor_distance_km"] = round(distance, 3)
    if containing:
        enriched["corridor_id"] = corridor["corridor_id"]
        enriched["corridor_name"] = corridor["name"]
    return enriched
