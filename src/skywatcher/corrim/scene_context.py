"""CORRIM: pair a checked scene sweep with flight context, history and utility records.

CORRIM is the only layer that may put imagery findings next to flight evidence. It
groups related features into sites and orders them by review salience: how much there
is for a person to look at. Salience is not a probability, and nothing here states a
purpose, an intent or a link between the aircraft and a site.

A flight track over or near a site adds nothing on its own. It counts only for a site
that already has at least two independent ground cues.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from fr24.rlsm_georeference import distance_m
from fr24.rlsm_playhead import ScreenState, bind_panel, read_screen_state
from skywatcher.core.resource_root import resource_root
from skywatcher.corrim.map_position import MapPosition
from skywatcher.satim.scene_sweep import METHOD_VERSION as SWEEP_VERSION
from skywatcher.satim.scene_sweep import PROMPT_VERSION, TILING_VERSION, analyse, make_views
from skywatcher.satim.scene_sweep.relations import CLEARINGS, gap
from skywatcher.satim.scene_sweep.sweep import LIMITATIONS

REPO_ROOT = resource_root()
HISTORY_CSV = REPO_ROOT / "reports" / "source_drops" / "fr24_capture_review_worklist.csv"
REPORT_VERSION = "corrim.scene_context.v0.1"

Locator = Callable[[float, float], "tuple[float, float] | None"]  # source px -> (lat, lon)

# Provisional review-ordering weights, reported with every score and stamped by
# REPORT_VERSION. They are not calibrated against outcomes.
CUE_WEIGHTS = {
    "DISTINCT_STRUCTURE": 2,
    "UNCLASSIFIED_OBJECT": 1,
    "PAIRED_STRUCTURES": 1,
    "MAINTAINED_CLEARING": 2,
    "ACCESS_SHARED_WITH_BUILDING": 2,
    "ACCESS_PASSES_BUILDING": 1,
    "SINGLE_VISIBLE_ACCESS": 1,
    "UTILITY_LINE_CROSSES_CLEARING": 1,
    "ROOFTOP_SOLAR": 1,
    "PIXEL_CHECK_SUPPORTS": 1,
    "FLIGHT_TRACK_NEAR": 1,
}
MIN_GROUND_CUES_FOR_TRACK = 2
_DISTINCT = {"VAE-BLD-007", "VAE-BLD-008", "VAE-LIN-015", "VAE-LIN-016", "VAE-PRT-001"} | {
    f"VAE-INF-{n:03d}" for n in (2, 4, 5, 6, 7, 8, 9, 10, 11)
}
_NEAR_SHARE = 0.10  # of the map width

# Catalog element -> asset_subtype values in an AguaYLuz utility_assets.jsonl. Water tanks
# are listed apart, in the hydro inventory beside it.
_ASSET_CLASSES = {
    "VAE-INF-004": {"Substation"},
    "VAE-INF-008": {"wastewater_treatment", "treatment"},
    "VAE-HYD-005": {"reservoir"},
}
_TANK = "VAE-INF-009"
_TANK_FILE = Path("hydro") / "features_tank.jsonl"
_TANK_CAVEAT = "Recorded tanks are common, so one nearby is weak support."
_NO_TANK_CAVEAT = "Most private and industrial tanks are not recorded."
_LOOKUP_ELEMENTS = set(_ASSET_CLASSES) | {_TANK, "VAE-INF-003", "VAE-INF-007"}
_MATCH_RADIUS_M = 250.0


def aircraft_history(registration: str | None, path: Path = HISTORY_CSV) -> dict[str, Any]:
    """Logged captures of one aircraft: how many, when, and how far they were reviewed."""
    reg = (registration or "").strip().upper()
    if not reg:
        return {"status": "NO_REGISTRATION", "registration": None}
    if not path.is_file():
        return {"status": "NO_HISTORY_SOURCE", "registration": reg}
    with path.open(encoding="utf-8", newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if (row.get("registration") or "").strip().upper() == reg]
    if not rows:
        return {"status": "NO_LOGGED_CAPTURES", "registration": reg}
    dates = sorted(row["filename_ts"][:10] for row in rows if row.get("filename_ts"))
    located = sum(1 for row in rows if row.get("capture_bbox_min_lon"))
    return {
        "status": "LOGGED_CAPTURES",
        "registration": reg,
        "captures": len(rows),
        "days": len(set(dates)),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "review_status": dict(Counter(row.get("review_status") or "unknown" for row in rows)),
        "captures_with_location": located,
        "previous_visits_to_this_place": "NOT_ESTABLISHED",
        "note": (
            "Counts are logged screenshots, not flights. "
            + ("No logged capture has a map location, so" if not located else "Locations were not compared here, so")
            + " this cannot say whether the aircraft was here before."
        ),
    }


@lru_cache(maxsize=2)
def _assets(path: str, _mtime: float) -> tuple[dict[str, Any], ...]:
    wanted = set().union(*_ASSET_CLASSES.values())
    kept = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                if row.get("asset_subtype") in wanted:
                    kept.append(row)
    return tuple(kept)


@lru_cache(maxsize=2)
def _tanks(path: str, _mtime: float) -> tuple[dict[str, Any], ...]:
    """Tanks of the AguaYLuz hydro inventory, in the shape of a utility asset."""
    with open(path, encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    return tuple(
        {"asset_id": row.get("feature_id"), "lat": row["lat"], "lon": row["lon"], "evidence_tier": "T2"}
        for row in rows
        if row.get("feature_type") == "tank" and row.get("lat") is not None and row.get("lon") is not None
    )


def _records(element_id: str, assets_path: Path) -> list[dict[str, Any]]:
    if element_id == _TANK:
        path = assets_path.parent / _TANK_FILE
        return list(_tanks(str(path), path.stat().st_mtime)) if path.is_file() else []
    classes = _ASSET_CLASSES.get(element_id, set())
    return [
        row for row in _assets(str(assets_path), assets_path.stat().st_mtime)
        if row.get("asset_subtype") in classes and row.get("lat") is not None and row.get("lon") is not None
    ]


def infrastructure_lookup(
    element_id: str, location: tuple[float, float] | None, assets_path: Path | None
) -> dict[str, Any] | None:
    """Compare a utility-like feature with AguaYLuz records. None when not applicable."""
    if element_id not in _LOOKUP_ELEMENTS:
        return None
    if assets_path is None or not assets_path.is_file():
        return {"status": "NO_COVERAGE", "detail": "No utility asset file is configured."}
    rows = _records(element_id, assets_path)
    if not rows:
        return {"status": "NO_COVERAGE", "detail": "The utility records hold no located assets of this kind."}
    if location is None:
        return {"status": "UNLOCATED", "detail": "The image has no map position, so records cannot be compared."}
    near = sorted(
        ((distance_m(*location, float(row["lat"]), float(row["lon"])), row) for row in rows), key=lambda item: item[0]
    )
    within = sum(1 for metres, _ in near if metres <= _MATCH_RADIUS_M)
    tank = element_id == _TANK
    if not within:
        caveat = _NO_TANK_CAVEAT if tank else "The records may be incomplete."
        return {"status": "NO_MATCH", "detail": f"No record of this kind within {_MATCH_RADIUS_M:.0f} m. {caveat}"}
    metres, nearest = near[0]
    found = "1 record" if within == 1 else f"{within} records"
    return {
        "status": "MATCH",
        "detail": (
            f"{found} of this kind within {_MATCH_RADIUS_M:.0f} m, nearest {metres:.0f} m away. "
            f"Proximity does not confirm identity.{' ' + _TANK_CAVEAT if tank else ''}"
        ),
        "records_within_radius": within,
        "asset_id": nearest.get("asset_id"),
        "evidence_tier": nearest.get("evidence_tier"),
        "distance_m": round(metres),
    }


def _track_points(state: ScreenState) -> list[tuple[int, int]]:
    small = state.track_mask.resize(
        (max(1, state.width // 6), max(1, state.height // 6)), Image.Resampling.BOX
    )
    data = small.tobytes()
    return [(i % small.width * 6 + 3, i // small.width * 6 + 3) for i, value in enumerate(data) if value > 40]


def track_relation(
    boxes: list[tuple[float, ...]], state: ScreenState, points: list[tuple[int, int]], locate: Locator | None
) -> dict[str, Any]:
    if not points:
        return {"relation": "NOT_IN_FRAME", "distance_px": None, "distance_m": None}
    distance, box, point = min(
        ((gap(box, (x, y, x, y)), box, (x, y)) for box in boxes for x, y in points), key=lambda item: item[0]
    )
    metres = None
    if locate and distance:
        x = min(max(point[0], box[0]), box[2])
        y = min(max(point[1], box[1]), box[3])
        here, there = locate(x, y), locate(*point)
        if here and there:
            metres = round(distance_m(*here, *there))
    near = _NEAR_SHARE * (state.viewport[2] - state.viewport[0])
    relation = "CROSSES" if distance <= 3 else "NEAR" if distance <= near else "NOT_NEAR"
    return {"relation": relation, "distance_px": round(distance), "distance_m": metres}


def _sites(features: list[dict[str, Any]], relations: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    parent = {f["feature_id"]: f["feature_id"] for f in features if f["state"] != "REJECTED_BY_CHECK"}

    def find(key: str) -> str:
        while parent[key] != key:
            key = parent[key]
        return key

    for relation in relations:
        for key in (relation["object"], relation.get("via")):
            if key:
                parent[find(relation["subject"])] = find(key)
    groups: dict[str, list[dict[str, Any]]] = {}
    for feature in features:
        if feature["feature_id"] in parent:
            groups.setdefault(find(feature["feature_id"]), []).append(feature)
    return list(groups.values())


def _ground_cues(members: list[dict[str, Any]], relations: list[dict[str, Any]]) -> dict[str, list[str]]:
    ids = {f["feature_id"] for f in members}
    cues: dict[str, list[str]] = {}
    for f in members:
        # An object outside the catalog is distinct only when a pixel check backs its shape.
        unclassified = f["element_id"] == "UNCATALOGUED" and not f["path_px"] and f["clarity"] != "LOW"
        if unclassified and f["state"] != "CHECK_SUPPORTS":
            cues.setdefault("UNCLASSIFIED_OBJECT", []).append(f["feature_id"])
        elif unclassified or f["element_id"] in _DISTINCT:
            cues.setdefault("DISTINCT_STRUCTURE", []).append(f["feature_id"])
            if f["state"] == "CHECK_SUPPORTS":
                cues.setdefault("PIXEL_CHECK_SUPPORTS", []).append(f["feature_id"])
        if f["element_id"] in CLEARINGS:
            cues.setdefault("MAINTAINED_CLEARING", []).append(f["feature_id"])
        if f["element_id"] == "VAE-INF-001":
            cues.setdefault("ROOFTOP_SOLAR", []).append(f["feature_id"])
    for relation in relations:
        if relation["subject"] in ids and relation["relation"] in CUE_WEIGHTS:
            cues.setdefault(relation["relation"], []).extend(
                key for key in (relation["subject"], relation["object"], relation.get("via")) if key
            )
    return {name: sorted(set(found)) for name, found in cues.items()}


def rank_sites(
    features: list[dict[str, Any]], relations: list[dict[str, Any]], state: ScreenState, locate: Locator | None = None
) -> list[dict[str, Any]]:
    points = _track_points(state)
    sites: list[dict[str, Any]] = []
    for members in _sites(features, relations):
        cues = _ground_cues(members, relations)
        # A route's bounding box covers ground the route never touches; use areas when there are any.
        boxes = [f["box_px"] for f in members if not f["path_px"]] or [f["box_px"] for f in members]
        track = track_relation(boxes, state, points, locate)
        scored = {name: CUE_WEIGHTS[name] for name in cues}
        independent = [name for name in cues if name != "PIXEL_CHECK_SUPPORTS"]
        if track["relation"] in {"CROSSES", "NEAR"} and len(independent) >= MIN_GROUND_CUES_FOR_TRACK:
            scored["FLIGHT_TRACK_NEAR"] = CUE_WEIGHTS["FLIGHT_TRACK_NEAR"]
        track["counted"] = "FLIGHT_TRACK_NEAR" in scored
        settings = {f["setting"] for f in members}
        sites.append(
            {
                "feature_ids": [f["feature_id"] for f in members],
                "residential": settings != {"NON_RESIDENTIAL"},
                "salience": sum(scored.values()),
                "cues": [
                    {"cue": name, "weight": weight, "feature_ids": cues.get(name, [])}
                    for name, weight in sorted(scored.items(), key=lambda item: -item[1])
                ],
                "flight_track": track,
            }
        )
    sites.sort(key=lambda site: (-site["salience"], site["feature_ids"][0]))
    for index, site in enumerate(sites, start=1):
        site["site_id"] = f"S-{index:03d}"
    return sites


def sweep_context(
    image: Image.Image,
    *,
    source_sha256: str,
    answer: Any,
    runner: dict[str, Any],
    panel_text: str | None = None,
    registration: str | None = None,
    assets_path: Path | None = None,
    history_path: Path = HISTORY_CSV,
    position: MapPosition | None = None,
    state: ScreenState | None = None,
    prompt_version: str = PROMPT_VERSION,
) -> dict[str, Any]:
    """The full on-screen report for one image. Calls no model and stores nothing."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    state = state or read_screen_state(image)
    locate = position.locate if position else None
    analysis = analyse(answer, image, state, make_views(image, state))
    panel = bind_panel(state, panel_text)
    for feature in analysis.features:
        x0, y0, x1, y1 = feature["box_px"]
        where = locate((x0 + x1) / 2, (y0 + y1) / 2) if locate else None
        feature["infrastructure"] = infrastructure_lookup(feature["element_id"], where, assets_path)
    read_reg = (panel["reading"] or {}).get("registration")
    report = {
        "schema_version": REPORT_VERSION,
        "source_sha256": source_sha256,
        "versions": {"sweep": SWEEP_VERSION, "prompt": prompt_version, "tiling": TILING_VERSION},
        "runner": runner,
        "screen": state.to_dict(),
        "panel": panel,
        "map_position": position.to_dict() if position else {"status": "NOT_SET"},
        "sites": rank_sites(analysis.features, analysis.relations, state, locate),
        "features": analysis.features,
        "relations": analysis.relations,
        "views": analysis.views,
        "aircraft_history": aircraft_history(registration or read_reg, history_path),
        "salience_note": (
            "Salience orders sites for review. It is not a probability and says nothing about purpose. "
            "A flight track alone adds zero."
        ),
        "track_note": (
            "FR24 draws the whole recorded flight, joined by straight lines between position reports. "
            "A line across a site is not a measured overflight of it."
        ),
        "limitations": list(LIMITATIONS),
        "review_required": True,
    }
    loaded: dict[str, Any] = json.loads(json.dumps(report))
    return loaded


def redact_for_export(report: dict[str, Any]) -> dict[str, Any]:
    """Copy of a report that is safe to share.

    Dwellings keep only their physical class, geometry in image pixels and check results.
    Free text can carry street or place names, so it is removed rather than filtered.
    Anything not clearly non-residential is treated as residential. A public record's id
    or distance would give away where the image is, so every feature keeps only the lookup
    status. No report holds coordinates, image crops or file names in the first place.
    """
    out: dict[str, Any] = json.loads(json.dumps(report))
    private = {fid for site in out["sites"] if site["residential"] for fid in site["feature_ids"]}
    private |= {f["feature_id"] for f in out["features"] if f["setting"] != "NON_RESIDENTIAL"}
    for feature in out["features"]:
        if feature["infrastructure"]:
            feature["infrastructure"] = {"status": feature["infrastructure"]["status"]}
        if feature["feature_id"] not in private:
            continue
        feature["label"] = feature["element_name"]
        for key in ("visible_evidence", "ordinary_explanations", "ruled_out"):
            feature[key] = []
        feature["redacted"] = True
    for site in out["sites"]:
        if site["residential"]:
            site["flight_track"]["distance_m"] = None
    # Hashing the hash keeps exports of one image linkable without identifying the file.
    out["source_ref"] = hashlib.sha256(out.pop("source_sha256").encode()).hexdigest()[:16]
    out["redaction"] = "Residential and unclear settings: text and distances removed. All features: utility record details removed."
    return out
