"""Skywatcher wiring for the GIS viewer API.

Mounts the producer-agnostic ``/api/gis/*`` router (``server/backend/gis_api.py``,
mirrored from spiderweb-pr) with this producer's catalog and feature loaders, and
adds the skywatcher-specific routes:

* ``GET  /api/gis/layers/{layer_id}.geojson``             -- any catalog layer as GeoJSON
* ``POST /api/gis/tracks/aoi``                            -- per-aircraft time inside an area
* ``POST /api/gis/scenario``                              -- what-if zone (HYPOTHESIS)
* ``GET  /api/gis/features/{layer_id}/{feature_id}/history`` -- samples / sightings timeline

Features come from the same endpoint functions and loaders ``server/backend/main.py``
already serves under ``/api/geo/*`` (injected with :func:`configure`), so the map, the GIS API and the existing
endpoints never disagree. See docs/GIS_VIEWER_API.md.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from server.backend.gis_api import MAX_IDENTIFY_TOLERANCE_M, build_gis_router
from skywatcher import gis_airspace as air
from skywatcher import gis_query as gq
from skywatcher.fr24.track_imports import import_feature_collection, list_track_imports
from skywatcher.gis_catalog import build_gis_catalog

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = REPO_ROOT / "configs" / "gis_layer_catalog.json"
PRODUCER_REPO = "skywatcher-pr"
MAX_TRACK_SAMPLES = 200_000
DEFAULT_TRACK_WINDOW_S = 86_400


@dataclass(frozen=True)
class GisSources:
    """What the loaders read, supplied by ``server/backend/main.py`` through
    :func:`configure` (main builds the app, so this module never imports it back)."""

    adsb_rows: Callable[..., list[dict[str, Any]]]
    rlsm_positions: Callable[[], list[dict[str, Any]]]
    observations_geojson: Callable[[], dict[str, Any]]
    airports_geojson: Callable[[], dict[str, Any]]
    zones_geojson: Callable[[], dict[str, Any]]
    corridors_geojson: Callable[[], dict[str, Any]]
    density_geojson: Callable[[], dict[str, Any]]
    municipios_geojson: Callable[[], dict[str, Any]]
    adsb_db: Path
    rlsm_db: Path
    municipios_path: Path
    zones_available: bool


_sources: GisSources | None = None


def configure(sources: GisSources) -> None:
    global _sources
    _sources = sources


def _src() -> GisSources:
    if _sources is None:
        raise RuntimeError("gis_wiring.configure() has not been called")
    return _sources


@lru_cache(maxsize=1)
def _catalog_config() -> dict[str, Any]:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def _epoch(value: str | None) -> float | None:
    if value is None:
        return None
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()


# ─── Loaders ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TrackSamples:
    """ADS-B samples per aircraft, and what was left out to get them."""

    tracks: dict[str, list[air.TrackPoint]]
    aircraft: dict[str, dict[str, Any]]  # per aircraft: callsign, point_count, first_t, last_t
    start: float | None
    end: float | None
    window_defaulted: bool
    total: int
    stride: int

    def describe(self) -> dict[str, Any]:
        return {
            "start_utc": air.iso_utc(self.start),
            "end_utc": air.iso_utc(self.end),
            "window_defaulted": self.window_defaulted,
            "samples_recorded": self.total,
            "samples_used": sum(len(points) for points in self.tracks.values()),
            "one_in": self.stride,
        }


def adsb_samples(
    start: float | None = None,
    end: float | None = None,
    icao24: str | None = None,
    *,
    last_day: bool | None = None,
) -> TrackSamples:
    """ADS-B samples grouped by aircraft, time-ordered. Empty without a recorder DB.

    Without a time range the last 24 recorded hours are used (all of them for a
    single aircraft, unless ``last_day`` says otherwise). When the window holds
    more than ``MAX_TRACK_SAMPLES``, every aircraft is thinned by the same factor
    and keeps its first and last sample: no aircraft is dropped.
    """
    clauses = ["latitude IS NOT NULL", "longitude IS NOT NULL", "time_position IS NOT NULL"]
    params: list[Any] = []
    if icao24:
        clauses.append("icao24 = ?")
        params.append(icao24)
    if last_day is None:
        last_day = icao24 is None
    defaulted = start is None and end is None and last_day
    if defaulted:
        newest = _src().adsb_rows(
            f"SELECT MAX(time_position) AS t FROM adsb_state_vectors WHERE {' AND '.join(clauses)}", tuple(params)
        )
        if newest and newest[0]["t"] is not None:
            end = float(newest[0]["t"])
            start = end - DEFAULT_TRACK_WINDOW_S
    if start is not None:
        clauses.append("time_position >= ?")
        params.append(start)
    if end is not None:
        clauses.append("time_position <= ?")
        params.append(end)
    where = " AND ".join(clauses)
    aircraft = {
        str(row["icao24"]): row
        for row in _src().adsb_rows(
            f"""SELECT icao24, MAX(callsign) AS callsign, COUNT(*) AS point_count,
                       MIN(time_position) AS first_t, MAX(time_position) AS last_t
                FROM adsb_state_vectors WHERE {where} GROUP BY icao24""",
            tuple(params),
        )
    }
    total = sum(int(row["point_count"]) for row in aircraft.values())
    stride = max(1, -(-total // MAX_TRACK_SAMPLES))
    columns = "icao24, latitude, longitude, time_position"
    if stride == 1:
        query = f"SELECT {columns} FROM adsb_state_vectors WHERE {where} ORDER BY icao24, time_position"
    else:
        query = f"""SELECT {columns} FROM (
                        SELECT {columns},
                               ROW_NUMBER() OVER (PARTITION BY icao24 ORDER BY time_position) AS n,
                               COUNT(*) OVER (PARTITION BY icao24) AS total
                        FROM adsb_state_vectors WHERE {where})
                    WHERE (n - 1) % {stride} = 0 OR n = total
                    ORDER BY icao24, time_position"""
    tracks: dict[str, list[air.TrackPoint]] = {}
    for row in _src().adsb_rows(query, tuple(params)):
        tracks.setdefault(str(row["icao24"]), []).append(
            air.TrackPoint(float(row["longitude"]), float(row["latitude"]), float(row["time_position"]))
        )
    return TrackSamples(tracks, aircraft, start, end, defaulted, total, stride)


def _adsb_track_features() -> list[dict[str, Any]]:
    samples = adsb_samples()
    features = []
    for icao24, points in samples.tracks.items():
        if len(points) < 2:
            continue
        r = samples.aircraft[icao24]
        features.append(
            {
                "type": "Feature",
                "id": icao24,
                "geometry": {"type": "LineString", "coordinates": [[p.lon, p.lat] for p in points]},
                "properties": {
                    "icao24": icao24,
                    "callsign": (r.get("callsign") or "").strip() or None,
                    "point_count": r["point_count"],
                    "points_drawn": len(points),
                    "first_seen_utc": air.iso_utc(r.get("first_t")),
                    "last_seen_utc": air.iso_utc(r.get("last_t")),
                },
            }
        )
    return features


def _imported_track_features() -> list[dict[str, Any]]:
    """Tracks parsed from uploaded CSV/KML/KMZ/GPX files (skywatcher.fr24.track_imports)."""
    return list(import_feature_collection(_src().adsb_db)["features"])


def _rlsm_features() -> list[dict[str, Any]]:
    features = []
    for row in _src().rlsm_positions():
        lat, lon = row.get("position_lat"), row.get("position_lon")
        if lat is None or lon is None:
            continue
        features.append(
            {
                "type": "Feature",
                "id": str(row.get("aircraft_obs_id")),
                "geometry": {"type": "Point", "coordinates": [float(lon), float(lat)]},
                "properties": row,
            }
        )
    return features


def _latest_positions() -> dict[str, list[float]]:
    """Latest known position per aircraft: ADS-B (icao24), else RLSM (registration/callsign)."""
    latest: dict[str, list[float]] = {}
    for icao24, points in adsb_samples().tracks.items():
        if points:
            latest[icao24] = [points[-1].lon, points[-1].lat]
    for feature in sorted(_rlsm_features(), key=lambda f: str((f["properties"] or {}).get("observed_at") or "")):
        props = feature["properties"]
        key = props.get("registration") or props.get("callsign")
        if key:
            latest[str(key)] = list(feature["geometry"]["coordinates"])
    return latest


def _relation_features() -> list[dict[str, Any]]:
    positions = _latest_positions()
    return air.nearest_airport_relations(positions, LOADERS["airports"]()) + air.corridor_relations(
        positions, LOADERS["corridors"]()
    )


def _with_ids(features: list[dict[str, Any]], id_field: str) -> list[dict[str, Any]]:
    """Set each feature's GeoJSON ``id`` from its own identifier property, so identify,
    search and query report the id that history and the scenario accept."""
    out = []
    for feature in features:
        value = (feature.get("properties") or {}).get(id_field)
        out.append({**feature, "id": str(value)} if value not in (None, "") else feature)
    return out


ID_FIELDS = {
    "observations": "observation_id",
    "rlsm_aircraft_positions": "aircraft_obs_id",
    "airports": "airport_id",
    "restricted_zones": "feature_id",
    "corridors": "corridor_id",
    "adsb_tracks": "icao24",
    "imported_tracks": "track_id",
    "aircraft_relations": "relation_id",
    "observation_density": "geoid",
    "municipios": "geoid",
}

_RAW_LOADERS: dict[str, Callable[[], list[dict[str, Any]]]] = {
    "observations": lambda: _src().observations_geojson()["features"],
    "rlsm_aircraft_positions": _rlsm_features,
    "airports": lambda: _src().airports_geojson()["features"],
    "restricted_zones": lambda: _src().zones_geojson()["features"],
    "corridors": lambda: _src().corridors_geojson()["features"],
    "adsb_tracks": _adsb_track_features,
    "imported_tracks": _imported_track_features,
    "aircraft_relations": _relation_features,
    "observation_density": lambda: list(_src().density_geojson().get("features") or []),
    "municipios": lambda: list(_src().municipios_geojson().get("features") or []),
}
LOADERS: dict[str, Callable[[], list[dict[str, Any]]]] = {
    layer_id: (lambda f=loader, field=ID_FIELDS[layer_id]: _with_ids(f(), field))
    for layer_id, loader in _RAW_LOADERS.items()
}


def _data_available(layer_id: str) -> bool:
    if layer_id not in LOADERS:
        return False
    if layer_id == "adsb_tracks":
        return _src().adsb_db.is_file()
    if layer_id == "imported_tracks":
        return bool(list_track_imports(_src().adsb_db))
    if layer_id == "rlsm_aircraft_positions":
        return _src().rlsm_db.is_file()
    if layer_id in ("restricted_zones", "corridors"):
        return _src().zones_available
    if layer_id == "aircraft_relations":
        return _src().adsb_db.is_file() or _src().rlsm_db.is_file()
    if layer_id in ("municipios", "observation_density"):
        return _src().municipios_path.is_file()
    return True


def gis_catalog() -> dict[str, Any]:
    return build_gis_catalog(_catalog_config(), data_available=_data_available)


async def feature_loader(layer_id: str) -> tuple[list[dict], dict]:
    loader = LOADERS.get(layer_id)
    if loader is None:
        return [], {"exists": False}
    return loader(), {"exists": _data_available(layer_id)}


# ─── Location context ─────────────────────────────────────────────────────────


def _containing_all(features: list[dict[str, Any]], lon: float, lat: float) -> list[dict[str, Any]]:
    point = (float(lon), float(lat))
    hits = []
    for feature in features:
        parts = gq.feature_parts(feature)
        if parts is None or not parts.polygons:
            continue
        if any(gq.point_in_polygon(point, rings) for rings in parts.polygons):
            props = feature.get("properties") or {}
            hits.append({"id": gq.feature_identifier(feature), "name": props.get("name")})
    return hits


def _areas_at(lon: float, lat: float) -> list[tuple[str, str, str | None]]:
    out: list[tuple[str, str, str | None]] = []
    for hit in _containing_all(LOADERS["municipios"](), lon, lat)[:1]:
        if hit["id"]:
            out.append(("municipio", hit["id"], hit["name"]))
    return out


async def location_context(lon: float, lat: float, loader: Any) -> dict[str, Any]:
    municipios, _ = await loader("municipios")
    zones, _ = await loader("restricted_zones")
    corridors, _ = await loader("corridors")
    municipio = _containing_all(municipios, lon, lat)
    return {
        "municipio": municipio[0] if municipio else None,
        "inside_zones": _containing_all(zones, lon, lat),
        "inside_corridors": _containing_all(corridors, lon, lat),
        "zones_note": "Zones and corridors are modelled buffers from gis_intelligence.py, not official airspace boundaries.",
    }


# ─── Domain routes ────────────────────────────────────────────────────────────

domain_router = APIRouter(prefix="/gis", tags=["gis"])


class AreaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    geometry: dict[str, Any]
    time_range: dict[str, str | None] | None = None
    tolerance_m: float = Field(default=gq.DEFAULT_TOLERANCE_M, gt=0, le=MAX_IDENTIFY_TOLERANCE_M)


class TracksAoiRequest(AreaRequest):
    icao24: str | None = Field(default=None, max_length=16)
    limit: int = Field(default=200, ge=1, le=2000)


class ScenarioRequest(AreaRequest):
    point_layers: list[str] = Field(default_factory=lambda: ["observations", "rlsm_aircraft_positions"])


def _parse_area(req: AreaRequest) -> tuple[gq.QueryArea, float | None, float | None, str | None, str | None]:
    try:
        area = gq.parse_geometry(req.geometry, tolerance_m=req.tolerance_m)
        start, end = gq.parse_time_range(req.time_range)
    except gq.GisQueryError as exc:
        raise HTTPException(422, str(exc)) from exc
    return area, _epoch(start), _epoch(end), start, end


@domain_router.get("/layers/{layer_id}.geojson")
async def gis_layer_geojson(layer_id: str) -> JSONResponse:
    if layer_id not in LOADERS:
        raise HTTPException(404, f"unknown or blocked layer {layer_id!r}")
    features, manifest = await feature_loader(layer_id)
    return JSONResponse(
        {"type": "FeatureCollection", "features": features, "gis_layer": {"layer_id": layer_id, **manifest}},
        media_type="application/geo+json",
    )


@domain_router.post("/tracks/aoi")
def gis_tracks_aoi(req: TracksAoiRequest) -> dict[str, Any]:
    """Per-aircraft entry/exit times and time inside the area, from ADS-B samples."""
    area, t0, t1, start, end = _parse_area(req)
    samples = adsb_samples(t0, t1, req.icao24)
    tracks = samples.tracks
    results = []
    for icao24, points in sorted(tracks.items()):
        result = air.time_in_area(points, area)
        if result["entered"]:
            results.append({"icao24": icao24, **result})
    results.sort(key=lambda r: (-r["seconds_inside"], r["icao24"]))
    return {
        "producer_repo": PRODUCER_REPO,
        "geometry": req.geometry,
        "time_range": {"start": start, "end": end},
        "sampling": samples.describe(),
        "aircraft_considered": len(tracks),
        "aircraft_entered": len(results),
        "aircraft": results[: req.limit],
        "truncated": len(results) > req.limit,
        "source_available": _src().adsb_db.is_file(),
        "method": "Crossings located by bisection on the straight segment between consecutive samples; time interpolated linearly. "
        + f"Samples more than {air.MAX_GAP_S // 60} minutes apart are not joined: nobody was watching in between.",
        "evidence_state": "COMPUTED",
    }


@domain_router.post("/scenario")
async def gis_scenario(req: ScenarioRequest) -> dict[str, Any]:
    """What-if zone: who would have entered a hypothetical area. Always HYPOTHESIS."""
    area, t0, t1, start, end = _parse_area(req)
    point_layers: dict[str, list[dict[str, Any]]] = {}
    catalog = {layer["layer_id"]: layer for layer in gis_catalog()["layers"]}
    for layer_id in req.point_layers:
        meta = catalog.get(layer_id)
        if meta is None or "Point" not in meta["geometry_types"] or layer_id not in LOADERS:
            raise HTTPException(422, f"{layer_id!r} is not a point layer of this catalog")
        features, _ = await feature_loader(layer_id)
        field = meta.get("temporal_field")
        if field and (start or end):
            features = [
                f for f in features
                if (key := gq.normalize_time((f.get("properties") or {}).get(field))) is not None
                and (not start or key >= start) and (not end or key <= end)
            ]
        point_layers[layer_id] = features
    samples = adsb_samples(t0, t1)
    result = air.what_if_zone(
        req.geometry,
        area,
        tracks=samples.tracks,
        point_layers=point_layers,
        zones=LOADERS["restricted_zones"](),
        areas_at=_areas_at,
        time_range=req.time_range,
    )
    if samples.tracks and samples.window_defaulted:
        result["notes"].append(
            f"No time range was given: tracks are the last 24 recorded hours, to {air.iso_utc(samples.end)}."
        )
    if samples.stride > 1:
        result["notes"].append(
            f"Tracks were thinned to one sample in {samples.stride}; short entries can be missing."
        )
    return result


@domain_router.get("/features/{layer_id}/{feature_id}/history")
async def gis_feature_history(layer_id: str, feature_id: str) -> dict[str, Any]:
    """Timeline for an aircraft (ADS-B samples, RLSM sightings) or an observation."""
    if layer_id == "adsb_tracks":
        points = adsb_samples(icao24=feature_id).tracks.get(feature_id, [])
        events = [{"time_utc": air.iso_utc(p.t), "lon": p.lon, "lat": p.lat, "kind": "adsb_sample"} for p in points]
    elif layer_id == "rlsm_aircraft_positions":
        features = LOADERS[layer_id]()
        anchor = next((f for f in features if f.get("id") == feature_id), None)
        if anchor is None:
            raise HTTPException(404, f"no feature {feature_id!r} in {layer_id!r}")
        props = anchor["properties"]
        keys = {k: props.get(k) for k in ("registration", "callsign") if props.get(k)}
        same = [
            f for f in features
            if any((f["properties"] or {}).get(k) == v for k, v in keys.items()) or f.get("id") == feature_id
        ]
        events = sorted(
            (
                {
                    "time_utc": (f["properties"] or {}).get("observed_at"),
                    "lon": f["geometry"]["coordinates"][0],
                    "lat": f["geometry"]["coordinates"][1],
                    "kind": "rlsm_sighting",
                    "feature_id": f.get("id"),
                    "position_error_m": (f["properties"] or {}).get("position_error_m"),
                }
                for f in same
            ),
            key=lambda e: str(e["time_utc"] or ""),
        )
    elif layer_id == "observations":
        feature = next((f for f in LOADERS[layer_id]() if f.get("id") == feature_id), None)
        if feature is None:
            raise HTTPException(404, f"no feature {feature_id!r} in {layer_id!r}")
        props = feature["properties"]
        events = [{
            "time_utc": props.get("event_datetime"),
            "lon": feature["geometry"]["coordinates"][0],
            "lat": feature["geometry"]["coordinates"][1],
            "kind": "observation",
            "duration_seconds": props.get("duration_seconds"),
            "synthetic": props.get("synthetic"),
        }]
    else:
        raise HTTPException(404, f"layer {layer_id!r} has no temporal source")
    return {
        "producer_repo": PRODUCER_REPO,
        "layer_id": layer_id,
        "feature_id": feature_id,
        "event_count": len(events),
        "events": events,
        "evidence_state": "COMPUTED",
    }


core_router = build_gis_router(
    producer_repo=PRODUCER_REPO,
    catalog_provider=gis_catalog,
    feature_loader=feature_loader,
    location_context=location_context,
)
