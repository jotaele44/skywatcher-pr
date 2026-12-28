"""Code checks on each claimed feature.

A check returns PASSED, FAILED or NOT_EVALUATED with a reason. A failed feature is kept
and marked, never silently dropped, and a check that cannot run says so rather than
passing.
"""

from __future__ import annotations

import math
from typing import Any

from PIL import Image

from fr24.rlsm_playhead import ScreenState
from skywatcher.satim.paths import trace_dirt_paths_in_image

PASSED, FAILED, NOT_EVALUATED = "PASSED", "FAILED", "NOT_EVALUATED"
Box = tuple[float, float, float, float]

CIRCULAR_ELEMENTS = {"VAE-INF-007", "VAE-INF-009", "VAE-BLD-007"}
WATER_ELEMENTS = {"VAE-BLD-008"}
UNPAVED_ELEMENTS = {"VAE-LIN-001", "VAE-LIN-003", "VAE-LIN-004"}

# Provisional values, stamped by sweep.METHOD_VERSION.
_MIN_SIDE = 8
_TRACK_PATH_SHARE = 0.4
_TRACK_BOX_SHARE = 0.35
_PIN_SHARE = 0.35
_RAYS = 48
_ARC_SHARE = 0.55
_EDGE = 10.0
_WATER_SHARE = 0.4


def _result(name: str, status: str, detail: str) -> dict[str, str]:
    return {"check": name, "status": status, "detail": detail}


def box_int(box: Box, image: Image.Image) -> tuple[int, int, int, int]:
    x0 = min(max(0, int(box[0])), image.width - 1)
    y0 = min(max(0, int(box[1])), image.height - 1)
    return x0, y0, min(image.width, max(x0 + 1, math.ceil(box[2]))), min(image.height, max(y0 + 1, math.ceil(box[3])))


def check_position(box: Box, path: list[tuple[float, float]], state: ScreenState) -> dict[str, str]:
    points = path or [((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)]
    inside = sum(state.in_map(*point) for point in points)
    if min(box[2] - box[0], box[3] - box[1]) < _MIN_SIDE and not path:
        return _result("position", FAILED, f"Smaller than {_MIN_SIDE} px; too small to assess.")
    if inside * 2 < len(points):
        return _result("position", FAILED, "Outside the visible map area or under app controls.")
    return _result("position", PASSED, "Inside the visible map area.")


def check_overlay(
    box: Box, path: list[tuple[float, float]], state: ScreenState, hsv: Image.Image
) -> dict[str, str]:
    """Reject flight-track lines, the aircraft icon and coloured map pins."""
    if state.icon:
        a, b, c, d = state.icon
        overlap = max(0.0, min(box[2], c) - max(box[0], a)) * max(0.0, min(box[3], d) - max(box[1], b))
        if overlap > 0.5 * (box[2] - box[0]) * (box[3] - box[1]):
            return _result("overlay", FAILED, "This is the aircraft icon.")
    track = state.track_mask
    if path:
        samples = _along(path, 4)
        on = sum(1 for x, y in samples if _near_mask(track, x, y))
        if on > _TRACK_PATH_SHARE * len(samples):
            return _result("overlay", FAILED, "Follows the drawn flight track.")
    area = box_int(box, track)
    share = _mean(track.crop(area)) / 255
    if share > _TRACK_BOX_SHARE:
        return _result("overlay", FAILED, "Mostly covered by the drawn flight track.")
    pin = _share(hsv.crop(area), lambda h, s, v: 18 <= h <= 38 and s >= 0.6 and v >= 0.65)
    if state.profile != "PLAIN_IMAGE" and pin > _PIN_SHARE:
        return _result("overlay", FAILED, "Matches the colour of a drawn map pin.")
    return _result("overlay", PASSED, "Not the flight track, aircraft icon or an orange map pin. Text labels are not tested.")


def _mean(image: Image.Image) -> float:
    histogram = image.histogram()
    return sum(value * count for value, count in enumerate(histogram)) / max(1, sum(histogram))


def _near_mask(mask: Image.Image, x: float, y: float) -> bool:
    return mask.crop((int(x) - 3, int(y) - 3, int(x) + 4, int(y) + 4)).getbbox() is not None


def _along(path: list[tuple[float, float]], step: float) -> list[tuple[float, float]]:
    points = [path[0]]
    for (ax, ay), (bx, by) in zip(path, path[1:], strict=False):
        count = max(1, round(math.hypot(bx - ax, by - ay) / step))
        points += [(ax + (bx - ax) * i / count, ay + (by - ay) * i / count) for i in range(1, count + 1)]
    return points


def _share(hsv: Image.Image, test: Any) -> float:
    small = hsv.copy()
    small.thumbnail((64, 64), Image.Resampling.BOX)
    data = small.tobytes()
    hits = sum(
        1 for i in range(0, len(data), 3) if test(data[i] * 360 / 255, data[i + 1] / 255, data[i + 2] / 255)
    )
    return hits / max(1, len(data) // 3)


def check_circle(box: Box, gray: Image.Image) -> dict[str, str]:
    """Look for one circular edge near the box outline.

    Rays leave the best centre; the strongest brightness step on each ray must fall at
    nearly the same radius for enough of the circle.
    """
    width, height = box[2] - box[0], box[3] - box[1]
    if min(width, height) < 14:
        return _result("circle", NOT_EVALUATED, "Too few pixels to measure a circular edge.")
    if max(width, height) > 1.45 * min(width, height):
        return _result("circle", NOT_EVALUATED, "The box is not square, so it does not frame one circle.")
    pad = 0.35 * max(width, height)
    area = box_int((box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad), gray)
    patch = gray.crop(area)
    scale = 96 / max(patch.size)
    patch = patch.resize((round(patch.width * scale), round(patch.height * scale)), Image.Resampling.BICUBIC)
    data, w, h = patch.tobytes(), patch.width, patch.height
    radius = (width + height) / 4 * scale
    cx0, cy0 = ((box[0] + box[2]) / 2 - area[0]) * scale, ((box[1] + box[3]) / 2 - area[1]) * scale
    angles = [2 * math.pi * i / _RAYS for i in range(_RAYS)]
    lo, hi = max(3, int(radius * 0.7)), int(radius * 1.3) + 1

    def at(x: float, y: float) -> int:
        return data[min(h - 1, max(0, round(y))) * w + min(w - 1, max(0, round(x)))]

    best, best_radius = 0.0, 0.0
    shifts = [k * radius * 0.08 for k in range(-3, 4)]
    for dx in shifts:
        for dy in shifts:
            steps = []
            for angle in angles:
                ca, sa = math.cos(angle), math.sin(angle)
                ray = [at(cx0 + dx + ca * r, cy0 + dy + sa * r) for r in range(lo - 2, hi + 3)]
                edges = [abs(ray[i + 2] - ray[i - 2]) for i in range(2, len(ray) - 2)]
                peak = max(edges)
                steps.append((lo + edges.index(peak), peak))
            for r in range(lo, hi):
                tolerance = max(1.5, 0.08 * r)
                share = sum(1 for found, peak in steps if peak >= _EDGE and abs(found - r) <= tolerance) / _RAYS
                if share > best:
                    best, best_radius = share, r / scale
    detail = f"A circular edge covers {best:.0%} of the outline (radius about {best_radius:.0f} px)."
    return _result("circle", PASSED if best >= _ARC_SHARE else FAILED, detail)


def check_water_colour(box: Box, hsv: Image.Image) -> dict[str, str]:
    inset_x, inset_y = (box[2] - box[0]) * 0.2, (box[3] - box[1]) * 0.2
    core = hsv.crop(box_int((box[0] + inset_x, box[1] + inset_y, box[2] - inset_x, box[3] - inset_y), hsv))
    share = _share(core, lambda h, s, v: 135 <= h <= 235 and s >= 0.12 and v >= 0.25)
    detail = f"{share:.0%} of the centre is green-blue to blue. Colour alone does not prove water."
    return _result("water_colour", PASSED if share >= _WATER_SHARE else FAILED, detail)


def check_unpaved(box: Box, image: Image.Image) -> dict[str, str]:
    """Corroborate an unpaved track with the pixel dirt-path tracer."""
    area = box_int(box, image)
    if min(area[2] - area[0], area[3] - area[1]) < 40:
        return _result("dirt_path_tracer", NOT_EVALUATED, "The region is too small for the tracer.")
    found = len(trace_dirt_paths_in_image(image.crop(area)).paths)
    if found:
        return _result("dirt_path_tracer", PASSED, f"The pixel tracer also finds {found} unpaved path(s) here.")
    return _result("dirt_path_tracer", NOT_EVALUATED, "The pixel tracer found no path; it misses paved and shaded tracks.")


def run_checks(feature: dict[str, Any], state: ScreenState, image: Image.Image, hsv: Image.Image, gray: Image.Image) -> list[dict[str, str]]:
    box, path, element = feature["box_px"], feature["path_px"], feature["element_id"]
    checks = [check_position(box, path, state), check_overlay(box, path, state, hsv)]
    if any(check["status"] == FAILED for check in checks):
        return checks
    if element in CIRCULAR_ELEMENTS or feature["shape"] == "CIRCULAR":
        checks.append(check_circle(box, gray))
    if element in WATER_ELEMENTS:
        checks.append(check_water_colour(box, hsv))
    if element in UNPAVED_ELEMENTS:
        checks.append(check_unpaved(box, image))
    return checks
