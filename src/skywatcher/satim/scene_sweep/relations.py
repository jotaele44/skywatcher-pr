"""Relations between features, computed from their geometry in one image.

The model supplies boxes and paths; whether a line crosses a clearing or a route goes
past another building is decided here, so each relation can be recomputed and disputed.
"""

from __future__ import annotations

import math
from typing import Any

Point = tuple[float, float]

ACCESS = {"VAE-LIN-001", "VAE-LIN-002", "VAE-LIN-003", "VAE-LIN-004", "VAE-LIN-008"}
UTILITY_LINES = {"VAE-INF-003", "VAE-LIN-010"}
CLEARINGS = {"VAE-VEG-008", "VAE-VEG-013", "VAE-AGR-009", "VAE-EXC-002", "VAE-BLD-010"}
BUILDINGS = {"VAE-BLD-001", "VAE-BLD-002", "VAE-BLD-004", "VAE-BLD-005", "VAE-BLD-006", "VAE-INF-010"}

_PASS_DISTANCE = 0.8  # of the building's shorter side
_END_SHARE = 0.12  # of the route's length counted as its end
_JOIN_SHARE = 0.03  # of the scene's longer side: how close two route pieces must come to join
_ATTACHED = ("VAE-BLD", "VAE-INF", "VAE-EXC", "VAE-HYD", "UNC")


def gap(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    return math.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3]))


def contains(outer: tuple[float, ...], inner: tuple[float, ...]) -> bool:
    cx, cy = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    bigger = (outer[2] - outer[0]) * (outer[3] - outer[1]) > 1.2 * (inner[2] - inner[0]) * (inner[3] - inner[1])
    return bigger and outer[0] <= cx <= outer[2] and outer[1] <= cy <= outer[3]


def _dense(path: list[Point]) -> list[Point]:
    points = [path[0]]
    for (ax, ay), (bx, by) in zip(path, path[1:], strict=False):
        count = max(1, round(math.hypot(bx - ax, by - ay) / 5))
        points += [(ax + (bx - ax) * i / count, ay + (by - ay) * i / count) for i in range(1, count + 1)]
    return points


def _relation(kind: str, subject: dict[str, Any], target: dict[str, Any], inferred: bool, detail: str) -> dict[str, Any]:
    return {
        "relation": kind,
        "subject": subject["feature_id"],
        "object": target["feature_id"],
        "basis": "PARTLY_INFERRED" if inferred else "VISIBLE_GEOMETRY",
        "detail": detail,
    }


def _chains(routes: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group route pieces that meet end to end or end to side into one visible network."""
    if not routes:
        return []
    xs = [x for r in routes for x, _ in r["path_px"]]
    ys = [y for r in routes for _, y in r["path_px"]]
    reach = max(12.0, _JOIN_SHARE * max(max(xs) - min(xs), max(ys) - min(ys)))
    dense = [_dense(r["path_px"]) for r in routes]
    group = list(range(len(routes)))
    for i in range(len(routes)):
        for j in range(len(routes)):
            if i == j or group[i] == group[j]:
                continue
            ends = (dense[i][0], dense[i][-1])
            if any(math.dist(end, point) <= reach for end in ends for point in dense[j]):
                old = group[j]
                group = [group[i] if g == old else g for g in group]
    return [[r for r, g in zip(routes, group, strict=True) if g == key] for key in dict.fromkeys(group)]


def relate(features: list[dict[str, Any]]) -> list[dict[str, Any]]:
    live = [f for f in features if f["state"] != "REJECTED_BY_CHECK"]
    clearings = [f for f in live if f["element_id"] in CLEARINGS]
    buildings = [f for f in live if f["element_id"] in BUILDINGS]
    routes = [f for f in live if f["element_id"] in ACCESS and len(f["path_px"]) >= 2]
    lines = [f for f in live if f["element_id"] in UTILITY_LINES and len(f["path_px"]) >= 2]
    out: list[dict[str, Any]] = []

    for line in lines:
        points = _dense(line["path_px"])
        for area in clearings:
            x0, y0, x1, y1 = area["box_px"]
            inside = sum(x0 <= x <= x1 and y0 <= y <= y1 for x, y in points)
            span = inside * 5 / max(1.0, min(x1 - x0, y1 - y0))
            if span >= 0.5:
                out.append(
                    _relation(
                        "UTILITY_LINE_CROSSES_CLEARING", line, area, line["partly_hidden"],
                        "The line runs across the clearing's bounding box. Box geometry; overhead lines have parallax.",
                    )
                )

    chains = _chains(routes)
    for area in clearings:
        reach = 0.06 * max(area["box_px"][2] - area["box_px"][0], area["box_px"][3] - area["box_px"][1])
        serving = []
        for chain in chains:
            ends = [point for route in chain for point in (route["path_px"][0], route["path_px"][-1])]
            distances = [gap(area["box_px"], (x, y, x, y)) for x, y in ends]
            if min(distances) <= reach < max(distances):
                serving.append(chain)
        if len(serving) == 1:
            nearest = min(serving[0], key=lambda r: gap(area["box_px"], r["box_px"]))
            out.append(
                _relation(
                    "SINGLE_VISIBLE_ACCESS", nearest, area, True,
                    "Only one route to this clearing is visible in this image. Others may be hidden by canopy or lie outside it.",
                )
            )
        for chain in serving:
            outside = [p for r in chain for p in _dense(r["path_px"]) if gap(area["box_px"], (*p, *p)) > 0]
            for building in buildings:
                box = building["box_px"]
                if gap(area["box_px"], box) == 0 or not outside:
                    continue  # the clearing's own building
                closest = min(outside, key=lambda p: gap(box, (*p, *p)))
                if gap(box, (*closest, *closest)) > _PASS_DISTANCE * min(box[2] - box[0], box[3] - box[1]):
                    continue
                route = min(chain, key=lambda r: gap(r["box_px"], (*closest, *closest)))
                out.append(
                    _relation(
                        "ACCESS_SHARED_WITH_BUILDING", route, area, len(chain) > 1 or route["partly_hidden"],
                        f"The visible route to this clearing also reaches building {building['feature_id']}, which stands "
                        "outside it. Says nothing about property lines, rights of way or permission.",
                    )
                )
                out[-1]["via"] = building["feature_id"]

    for route in routes:
        points = _dense(route["path_px"])
        tail = max(1, round(len(points) * _END_SHARE))
        middle = points[tail:-tail] if len(points) > 2 * tail else []
        for building in buildings:
            box = building["box_px"]
            limit = _PASS_DISTANCE * min(box[2] - box[0], box[3] - box[1])
            if not middle or min(gap(box, (x, y, x, y)) for x, y in middle) > limit:
                continue
            # A route that ends at the building serves it; it does not go past it.
            if min(gap(box, (x, y, x, y)) for x, y in (points[0], points[-1])) <= limit:
                continue
            out.append(
                _relation(
                    "ACCESS_PASSES_BUILDING", route, building, route["partly_hidden"],
                    "The route goes past this building before its end. Says nothing about property lines or rights of way.",
                )
            )

    rounds = [f for f in live if f["shape"] == "CIRCULAR" and f["element_id"].startswith(("VAE-INF", "VAE-BLD", "UNC"))]
    for i, first in enumerate(rounds):
        for second in rounds[i + 1 :]:
            a, b = first["box_px"], second["box_px"]
            size_a, size_b = max(a[2] - a[0], a[3] - a[1]), max(b[2] - b[0], b[3] - b[1])
            if first["element_id"] == second["element_id"] and max(size_a, size_b) <= 1.4 * min(size_a, size_b) and gap(a, b) <= 0.6 * size_a:
                out.append(_relation("PAIRED_STRUCTURES", first, second, False, "Adjacent round structures of similar size."))

    for outer in clearings + buildings:
        for inner in live:
            if inner is outer or inner["path_px"] or inner["element_id"] in CLEARINGS:
                continue
            if outer in buildings and inner in buildings:
                continue
            if contains(outer["box_px"], inner["box_px"]):
                out.append(_relation("WITHIN", inner, outer, False, "Lies inside the other feature's bounding box."))
            elif inner["element_id"].startswith(_ATTACHED) and gap(outer["box_px"], inner["box_px"]) == 0:
                out.append(_relation("ADJOINS", inner, outer, False, "The two bounding boxes touch or overlap."))
    return out
