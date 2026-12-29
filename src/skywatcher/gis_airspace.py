"""Airspace analytics for the GIS viewer (``/gis/tracks/aoi``, ``/gis/scenario``, relations).

Builds on the mirrored :mod:`skywatcher.gis_query` geometry (point-in-polygon, radius,
bbox) and adds three skywatcher-specific operations:

* :func:`time_in_area` -- when a sampled track entered and left an area of interest
  and how long it stayed. Boundary crossings are located on the straight segment
  between two samples by bisection, with time interpolated linearly along it. A
  segment whose two samples are both outside but which clips the area is counted in
  ``transits_between_samples`` with no duration: the samples cannot say how long.
* :func:`what_if_zone` -- a ``gis-scenario-result/1.0`` document
  (``schemas/gis_scenario_result_v1.schema.json``) listing the aircraft and
  observations that would have entered a hypothetical zone. Always ``HYPOTHESIS``,
  never persisted: it is a retrospective geometry test, not an airspace rule.
* :func:`nearest_airport_relations` / :func:`corridor_relations` -- aircraft to
  airport (proximity) and aircraft to corridor (containment) lines. These are spatial
  relations, not dependencies or attributions.

Pure functions: no I/O, no clock.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from federation.spatial_core import geodesic_distance_m
from skywatcher import gis_query as gq

CONTRACT_SCENARIO = "gis-scenario-result/1.0"
PRODUCER_REPO = "skywatcher-pr"
_BISECTION_STEPS = 30


@dataclass(frozen=True)
class TrackPoint:
    lon: float
    lat: float
    t: float  # seconds since the Unix epoch, UTC


def iso_utc(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    return datetime.fromtimestamp(float(seconds), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _point_feature(lon: float, lat: float) -> dict[str, Any]:
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {}}


def contains(area: gq.QueryArea, lon: float, lat: float) -> bool:
    parts = gq.feature_parts(_point_feature(lon, lat))
    return parts is not None and gq.intersects(parts, area)


def _segment_clips(area: gq.QueryArea, a: TrackPoint, b: TrackPoint) -> bool:
    line = {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[a.lon, a.lat], [b.lon, b.lat]]},
        "properties": {},
    }
    parts = gq.feature_parts(line)
    return parts is not None and gq.intersects(parts, area)


def _crossing(area: gq.QueryArea, a: TrackPoint, b: TrackPoint, a_inside: bool) -> float:
    """Fraction along a->b where the inside/outside state flips (a_inside != b_inside)."""
    lo, hi = 0.0, 1.0
    for _ in range(_BISECTION_STEPS):
        mid = (lo + hi) / 2
        inside = contains(area, a.lon + (b.lon - a.lon) * mid, a.lat + (b.lat - a.lat) * mid)
        if inside == a_inside:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# Two samples further apart than this are not one flight path: the aircraft landed,
# left coverage, or nobody was recording. (Parked aircraft are sampled every 15 min.)
MAX_GAP_S = 1200


def time_in_area(points: Sequence[TrackPoint], area: gq.QueryArea) -> dict[str, Any]:
    """Entry/exit intervals of one time-ordered track inside ``area``.

    Nothing is inferred across a gap longer than ``MAX_GAP_S``.
    """
    pts = sorted(points, key=lambda p: p.t)
    flags = [contains(area, p.lon, p.lat) for p in pts]
    intervals: list[dict[str, Any]] = []
    transits = 0
    start: float | None = pts[0].t if pts and flags[0] else None
    for i in range(1, len(pts)):
        a, b = pts[i - 1], pts[i]
        if b.t - a.t > MAX_GAP_S:
            if start is not None:
                intervals.append({"enter": start, "exit": a.t, "open_at_end": True})
            start = b.t if flags[i] else None
        elif flags[i - 1] != flags[i]:
            at = a.t + (b.t - a.t) * _crossing(area, a, b, flags[i - 1])
            if flags[i]:
                start = at
            elif start is not None:
                intervals.append({"enter": start, "exit": at})
                start = None
        elif not flags[i - 1] and _segment_clips(area, a, b):
            transits += 1
    if start is not None:
        intervals.append({"enter": start, "exit": pts[-1].t, "open_at_end": True})
    total = sum(iv["exit"] - iv["enter"] for iv in intervals)
    return {
        "point_count": len(pts),
        "points_inside": sum(flags),
        "entered": bool(intervals) or transits > 0,
        "intervals": [
            {
                "enter_utc": iso_utc(iv["enter"]),
                "exit_utc": iso_utc(iv["exit"]),
                "seconds": round(iv["exit"] - iv["enter"], 1),
                "starts_inside": bool(flags and iv["enter"] == pts[0].t and flags[0]),
                "open_at_end": bool(iv.get("open_at_end")),
            }
            for iv in intervals
        ],
        "seconds_inside": round(total, 1),
        "first_entry_utc": iso_utc(intervals[0]["enter"]) if intervals else None,
        "last_exit_utc": iso_utc(intervals[-1]["exit"]) if intervals else None,
        "transits_between_samples": transits,
    }


def _scenario_id(kind: str, inputs: Mapping[str, Any], evidence: Any) -> str:
    payload = {"kind": kind, "inputs": inputs, "evidence_sha256": hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


AreaLookup = Callable[[float, float], Sequence[tuple[str, str, str | None]]]


def what_if_zone(
    geometry: Mapping[str, Any],
    area: gq.QueryArea,
    *,
    tracks: Mapping[str, Sequence[TrackPoint]],
    point_layers: Mapping[str, Sequence[Mapping[str, Any]]],
    zones: Sequence[Mapping[str, Any]],
    areas_at: AreaLookup,
    time_range: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Who would have entered a hypothetical zone. ``tracks`` maps aircraft id to
    samples already limited to the time range; ``point_layers`` maps layer id to
    point features already time-filtered."""
    impacted: list[dict[str, Any]] = []
    areas: dict[tuple[str, str], str | None] = {}
    evidence: list[Any] = []
    for aircraft_id in sorted(tracks):
        result = time_in_area(tracks[aircraft_id], area)
        if not result["entered"]:
            continue
        impacted.append({"layer_id": "adsb_tracks", "feature_id": aircraft_id, "hops": None, "relation": "would_enter_zone"})
        evidence.append([aircraft_id, result["first_entry_utc"], result["seconds_inside"]])
        for p in tracks[aircraft_id]:
            if contains(area, p.lon, p.lat):
                for area_type, area_id, name in areas_at(p.lon, p.lat):
                    areas.setdefault((area_type, area_id), name)
                break
    for layer_id in sorted(point_layers):
        for feature in point_layers[layer_id]:
            anchor = gq.feature_anchor(feature)
            if anchor is None or not contains(area, anchor[0], anchor[1]):
                continue
            feature_id = gq.feature_identifier(feature)
            if feature_id is None:
                continue
            impacted.append({"layer_id": layer_id, "feature_id": feature_id, "hops": None, "relation": "inside_zone"})
            evidence.append([layer_id, feature_id])
            for area_type, area_id, name in areas_at(anchor[0], anchor[1]):
                areas.setdefault((area_type, area_id), name)
    for zone in zones:
        parts = gq.feature_parts(zone)
        if parts is not None and gq.intersects(parts, area):
            props = zone.get("properties") or {}
            zone_id = gq.feature_identifier(zone)
            if zone_id:
                areas.setdefault(("zone", zone_id), props.get("name"))
    inputs = {
        "selected": [],
        "parameters": {"geometry": dict(geometry), "time_range": dict(time_range) if time_range else None},
    }
    synthetic = any(i["layer_id"] == "observations" for i in impacted)
    notes = [
        "Retrospective geometry test: which recorded aircraft and observations fall inside the drawn area. "
        + "It is not an airspace rule, a restriction, or a finding about any operator.",
        "Track entries are located between recorded samples; a track that clips the area between two samples "
        + "is counted as entering, with no duration (see /gis/tracks/aoi).",
    ]
    if synthetic:
        notes.append("Includes observations from the committed synthetic package (synthetic: true), not real sightings.")
    if not tracks:
        notes.append("No ADS-B track samples were available for this time range on this deployment.")
    return {
        "contract_version": CONTRACT_SCENARIO,
        "producer_repo": PRODUCER_REPO,
        "scenario_id": _scenario_id("what_if_zone", inputs, evidence),
        "scenario_kind": "what_if_zone",
        "inputs": inputs,
        "impacted": impacted,
        "affected_areas": [
            {"area_type": area_type, "area_id": area_id, "name": name}
            for (area_type, area_id), name in sorted(areas.items())
        ],
        "unverified_links_used": False,
        "evidence_state": "HYPOTHESIS",
        "persisted": False,
        "notes": notes,
    }


def _relation_feature(
    relation_id: str, aircraft_id: str, origin: Sequence[float], target: Sequence[float], **props: Any
) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": relation_id,
        "geometry": {"type": "LineString", "coordinates": [list(origin[:2]), list(target[:2])]},
        "properties": {"relation_id": relation_id, "aircraft_id": aircraft_id, **props},
    }


def nearest_airport_relations(
    aircraft: Mapping[str, Sequence[float]], airports: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """One line per aircraft (latest known position) to its nearest airport."""
    anchored = [(gq.feature_anchor(a), a) for a in airports]
    candidates = [(anchor, a) for anchor, a in anchored if anchor is not None]
    out: list[dict[str, Any]] = []
    for aircraft_id in sorted(aircraft):
        lon, lat = aircraft[aircraft_id][:2]
        best = min(
            ((geodesic_distance_m(lon, lat, anchor[0], anchor[1]), anchor, a) for anchor, a in candidates),
            key=lambda item: item[0],
            default=None,
        )
        if best is None:
            continue
        distance, anchor, airport = best
        props = airport.get("properties") or {}
        out.append(
            _relation_feature(
                f"{aircraft_id}->airport:{gq.feature_identifier(airport)}",
                aircraft_id,
                (lon, lat),
                anchor,
                relation="nearest_airport",
                method="proximity",
                target_layer_id="airports",
                target_id=gq.feature_identifier(airport),
                target_name=props.get("name"),
                distance_m=round(distance, 1),
            )
        )
    return out


def corridor_relations(
    aircraft: Mapping[str, Sequence[float]], corridors: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """One line per (aircraft, corridor) where the aircraft's position is inside the corridor."""
    out: list[dict[str, Any]] = []
    for aircraft_id in sorted(aircraft):
        lon, lat = aircraft[aircraft_id][:2]
        point = gq.feature_parts(_point_feature(lon, lat))
        for corridor in corridors:
            parts = gq.feature_parts(corridor)
            if point is None or parts is None or not parts.polygons:
                continue
            if not any(gq.point_in_polygon((lon, lat), rings) for rings in parts.polygons):
                continue
            anchor = gq.feature_anchor(corridor) or [lon, lat]
            props = corridor.get("properties") or {}
            out.append(
                _relation_feature(
                    f"{aircraft_id}->corridor:{gq.feature_identifier(corridor)}",
                    aircraft_id,
                    (lon, lat),
                    anchor,
                    relation="inside_corridor",
                    method="containment",
                    target_layer_id="corridors",
                    target_id=gq.feature_identifier(corridor),
                    target_name=props.get("name"),
                    distance_m=round(geodesic_distance_m(lon, lat, anchor[0], anchor[1]), 1),
                )
            )
    return out
