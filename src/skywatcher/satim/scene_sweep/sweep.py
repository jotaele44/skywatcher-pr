"""Turn a model answer into checked, merged and related candidate features."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from fr24.rlsm_playhead import ScreenState

from .checks import FAILED, PASSED, run_checks
from .contract import UNCATALOGUED, SweepResultError, catalog_elements, validate_raw
from .relations import contains, relate
from .tiling import View

METHOD_VERSION = "satim.scene_sweep.v0.1.0"
_MERGE_IOU = 0.35
_CONFIDENCE = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
_SETTING = {"RESIDENTIAL": 2, "UNCLEAR": 1, "NON_RESIDENTIAL": 0}

LIMITATIONS = (
    "Features are candidates read from image pixels and need human review.",
    "A model can miss features or report ones that are not there. An empty list is not evidence of absence.",
    "Function, ownership, occupancy, access rights and anything out of sight are not assessed.",
)


@dataclass
class SweepAnalysis:
    features: list[dict[str, Any]]
    relations: list[dict[str, Any]]
    views: list[dict[str, Any]] = field(default_factory=list)


def _iou(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    inter = max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union else 0.0


def _place(raw: dict[str, Any], views: dict[str, View]) -> dict[str, Any]:
    view = views.get(raw["view_id"])
    if view is None:
        raise SweepResultError(f"The sweep result names an unknown view: {raw['view_id'][:40]}")
    ax, ay = view.to_source(raw["box"][0], raw["box"][1])
    bx, by = view.to_source(raw["box"][2], raw["box"][3])
    path = [view.to_source(x, y) for x, y in raw["path"]]
    catalog = catalog_elements()
    element = catalog.get(raw["element_id"])
    known = element is not None and element["owner"] == "SATIM"
    return {
        "element_id": raw["element_id"] if known else UNCATALOGUED,
        "element_name": element["name"] if known and element else "Not in the catalog",
        "label": raw["label"],
        "shape": raw["shape"],
        "box_px": (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)),
        "path_px": path if len(path) >= 2 else [],
        "views": [view.view_id],
        "visible_evidence": list(raw["visible_evidence"]),
        "ordinary_explanations": list(raw["ordinary_explanations"]),
        "ruled_out": list(raw["ruled_out"]),
        "never_implies": list(element["never_implies"]) if known and element else ["function", "ownership"],
        "partly_hidden": raw["partly_hidden"],
        "setting": raw["setting"],
        "clarity": raw["confidence"],
        "review_required": True,
    }


def _merge(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Join the same object reported from overlapping views."""
    merged: list[dict[str, Any]] = []
    for feature in features:
        for kept in merged:
            if kept["element_id"] != feature["element_id"] or set(kept["views"]) & set(feature["views"]):
                continue  # two reports from one view are two objects
            a, b = kept["box_px"], feature["box_px"]
            if _iou(a, b) < _MERGE_IOU and not (feature["path_px"] and (contains(a, b) or contains(b, a))):
                continue
            best = max(kept, feature, key=lambda f: (_CONFIDENCE[f["clarity"]], len(f["path_px"])))
            for key in ("label", "box_px", "path_px", "shape", "clarity"):
                kept[key] = best[key]
            for key in ("views", "visible_evidence", "ordinary_explanations", "ruled_out"):
                kept[key] = list(dict.fromkeys(kept[key] + feature[key]))
            kept["partly_hidden"] = kept["partly_hidden"] or feature["partly_hidden"]
            # The more private setting wins, so a disagreement never loosens redaction.
            kept["setting"] = max(kept["setting"], feature["setting"], key=lambda s: _SETTING[s])
            break
        else:
            merged.append(feature)
    return merged


def analyse(answer: Any, image: Image.Image, state: ScreenState, views: list[View]) -> SweepAnalysis:
    """Validate, place, merge, check and relate one model answer. Calls no model."""
    by_id = {view.view_id: view for view in views}
    features = _merge([_place(raw, by_id) for raw in validate_raw(answer)])
    rgb = image.convert("RGB")
    hsv, gray = rgb.convert("HSV"), rgb.convert("L")
    for index, feature in enumerate(features, start=1):
        feature["feature_id"] = f"F-{index:03d}"
        feature["checks"] = run_checks(feature, state, rgb, hsv, gray)
        placement, specific = feature["checks"][:2], feature["checks"][2:]
        if any(check["status"] == FAILED for check in placement):
            feature["state"] = "REJECTED_BY_CHECK"
        elif any(check["status"] == FAILED for check in specific):
            feature["state"] = "CHECK_DISAGREES"
        elif any(check["status"] == PASSED for check in specific):
            feature["state"] = "CHECK_SUPPORTS"
        else:
            feature["state"] = "MODEL_ONLY"
    return SweepAnalysis(features, relate(features), [view.to_dict() for view in views])
