"""Deterministic dirt-path tracing among vegetation for SATIM imagery.

Unpaved tracks under or between tree canopy read in RGB imagery as narrow,
warm-toned (soil) ribbons that are brighter and redder than the surrounding
green matrix. The tracer finds them in four stages:

1. **Bare-soil response.** Each analysis pixel gets a soil score from warm
   chroma (red over green and blue) and brightness, suppressed where the
   excess-green index says the pixel is vegetation.
2. **Ribbon enhancement.** The score is compared with its local background
   (a box mean much wider than a track), so a thin strip of soil in forest
   stands out while broad bare ground, such as a pasture, does not.
3. **Shape filtering.** Connected components are kept only when they are long
   and narrow (track-like), not compact blobs.
4. **Centerline tracing.** The surviving mask is skeletonized (Zhang-Suen),
   split into a graph of termini and junctions, short spurs are pruned, and
   collinear segments broken by canopy occlusion are bridged. Bridges are
   reported as inferred, never as observed track.

Everything here is visible image-pixel geometry: a traced path is a
``DIRT_PATH_CANDIDATE``, not a confirmed road, a right of way, an owner or a
purpose. All output-affecting constants are method-versioned and stamped into
each result, as in :mod:`skywatcher.satim.landscape.extractor`.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from PIL import Image

from .models import DirtPathTraceResult, PathNode, TracedPath

METHOD_VERSION = "satim.paths.dirt_path_tracer.v0.1.0"

METHOD_CONSTANTS: dict[str, Any] = {
    # Working resolution: the region of interest is resampled to at most this
    # many pixels (never upsampled), so tracks stay several pixels wide.
    "analysis_max_pixels": 360_000,
    # Bare-soil response.
    "warm_chroma_gain": 4.0,
    "excess_green_suppression": 6.0,
    "brightness_floor": 0.18,
    # Local-background comparison for ribbon enhancement.
    "background_radius_px": 9,
    # Hysteresis: strong pixels seed a track, weak pixels extend it.
    "ribbon_strong_sigma_k": 1.5,
    "ribbon_weak_sigma_k": 0.5,
    "ribbon_min_contrast": 0.03,
    "soil_min_score": 0.06,
    "closing_radius_px": 1,
    # Component shape filter.
    "min_component_px": 25,
    "max_mean_width_px": 9.0,
    "min_elongation": 3.0,
    # Graph cleanup.
    "spur_prune_px": 8,
    # A track among vegetation has vegetation on both flanks; bare-ground
    # edges (pastures, landslides) do not. Flanks are sampled this many track
    # widths out from the centerline.
    "flank_offset_widths": 2.0,
    "flank_max_soil_score": 0.12,
    "min_flank_vegetation_fraction": 0.55,
    "min_path_length_px": 30,
    # Occlusion bridging between path termini.
    "bridge_max_gap_px": 28,
    "bridge_max_angle_deg": 40.0,
    # Confidence weights (sum to 1).
    "confidence_weights": {
        "length": 0.25,
        "surface_contrast": 0.25,
        "width_consistency": 0.15,
        "observed_fraction": 0.15,
        "flank_vegetation": 0.20,
    },
    "confidence_length_saturation_px": 200.0,
}

CANDIDATE_CLASS = "DIRT_PATH_CANDIDATE"

LIMITATIONS: tuple[str, ...] = (
    "Visible image-pixel geometry only: no georeferencing, legal road status, "
    "ownership, access rights, purpose or use frequency is implied.",
    "Colour-based: tracks under closed canopy, in deep shadow, or freshly "
    "grassed over are missed; bare soil from landslides, erosion or "
    "drainage can produce false candidates.",
    "Bridged segments are inferred from geometry across occlusion and are "
    "not observed track.",
    "Screen chrome (map labels, UI panels) should be excluded with a region "
    "of interest; it is not detected automatically.",
)

Grid = list[list[float]]
Mask = list[list[bool]]
Pixel = tuple[int, int]  # (x, y)

_NEIGHBOURS: tuple[Pixel, ...] = (
    (0, -1),
    (1, -1),
    (1, 0),
    (1, 1),
    (0, 1),
    (-1, 1),
    (-1, 0),
    (-1, -1),
)


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _analysis_size(width: int, height: int, max_pixels: int) -> tuple[int, int]:
    if width * height <= max_pixels:
        return width, height
    scale = math.sqrt(max_pixels / (width * height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def _pixels(image: Image.Image) -> Iterable[Any]:
    flattened = getattr(image, "get_flattened_data", None)
    return flattened() if flattened is not None else image.getdata()


# ---------------------------------------------------------------------------
# Stage 1-2: soil response and ribbon enhancement
# ---------------------------------------------------------------------------


def soil_score(r: int, g: int, b: int) -> float:
    """Bare-soil response of one RGB pixel in [0, 1].

    High for warm, light, unvegetated surfaces (tan or brown soil); low for
    green vegetation, dark canopy and neutral grey surfaces.
    """
    total = float(r + g + b)
    if total <= 0:
        return 0.0
    brightness = total / (3.0 * 255.0)
    if brightness < METHOD_CONSTANTS["brightness_floor"]:
        return 0.0
    warm = ((r - g) + 0.5 * (r - b)) / total
    excess_green = (2.0 * g - r - b) / total
    response = _clamp01(warm * METHOD_CONSTANTS["warm_chroma_gain"])
    response *= _clamp01(1.0 - METHOD_CONSTANTS["excess_green_suppression"] * max(0.0, excess_green))
    return _clamp01(response * (0.5 + brightness))


def _box_mean(grid: Grid, radius: int) -> Grid:
    height = len(grid)
    width = len(grid[0]) if height else 0
    integral = [[0.0] * (width + 1) for _ in range(height + 1)]
    for y in range(height):
        running = 0.0
        row = grid[y]
        above = integral[y]
        current = integral[y + 1]
        for x in range(width):
            running += row[x]
            current[x + 1] = above[x + 1] + running
    out: Grid = [[0.0] * width for _ in range(height)]
    for y in range(height):
        y0 = max(0, y - radius)
        y1 = min(height, y + radius + 1)
        top = integral[y0]
        bottom = integral[y1]
        out_row = out[y]
        for x in range(width):
            x0 = max(0, x - radius)
            x1 = min(width, x + radius + 1)
            area = (y1 - y0) * (x1 - x0)
            out_row[x] = (bottom[x1] - bottom[x0] - top[x1] + top[x0]) / area
    return out


def _dilate(mask: Mask, radius: int) -> Mask:
    height = len(mask)
    width = len(mask[0]) if height else 0
    out: Mask = [[False] * width for _ in range(height)]
    for y in range(height):
        row = mask[y]
        for x in range(width):
            if not row[x]:
                continue
            for yy in range(max(0, y - radius), min(height, y + radius + 1)):
                out_row = out[yy]
                for xx in range(max(0, x - radius), min(width, x + radius + 1)):
                    out_row[xx] = True
    return out


def _erode(mask: Mask, radius: int) -> Mask:
    inverted = [[not v for v in row] for row in mask]
    return [[not v for v in row] for row in _dilate(inverted, radius)]


def _ribbon_mask(score: Grid) -> tuple[Mask, Grid]:
    """Hysteresis-threshold the soil score against its local background."""
    background = _box_mean(score, int(METHOD_CONSTANTS["background_radius_px"]))
    height = len(score)
    width = len(score[0]) if height else 0
    contrast: Grid = [
        [score[y][x] - background[y][x] for x in range(width)] for y in range(height)
    ]
    values = [v for row in contrast for v in row]
    if not values:
        return [], contrast
    mean = sum(values) / len(values)
    std = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
    floor = float(METHOD_CONSTANTS["ribbon_min_contrast"])
    strong_t = max(floor, mean + float(METHOD_CONSTANTS["ribbon_strong_sigma_k"]) * std)
    weak_t = max(floor, mean + float(METHOD_CONSTANTS["ribbon_weak_sigma_k"]) * std)
    soil_min = float(METHOD_CONSTANTS["soil_min_score"])
    weak = [
        [contrast[y][x] >= weak_t and score[y][x] >= soil_min for x in range(width)]
        for y in range(height)
    ]
    radius = int(METHOD_CONSTANTS["closing_radius_px"])
    if radius > 0:
        weak = _erode(_dilate(weak, radius), radius)
    mask: Mask = [[False] * width for _ in range(height)]
    for pixels in _components(weak):
        if any(contrast[y][x] >= strong_t for x, y in pixels):
            for x, y in pixels:
                mask[y][x] = True
    return mask, contrast


# ---------------------------------------------------------------------------
# Stage 3: connected components and shape filter
# ---------------------------------------------------------------------------


def _components(mask: Mask) -> list[list[Pixel]]:
    height = len(mask)
    width = len(mask[0]) if height else 0
    seen = [[False] * width for _ in range(height)]
    components: list[list[Pixel]] = []
    for y in range(height):
        for x in range(width):
            if not mask[y][x] or seen[y][x]:
                continue
            stack = [(x, y)]
            seen[y][x] = True
            pixels: list[Pixel] = []
            while stack:
                cx, cy = stack.pop()
                pixels.append((cx, cy))
                for dx, dy in _NEIGHBOURS:
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < width and 0 <= ny < height and mask[ny][nx] and not seen[ny][nx]:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            components.append(pixels)
    return components


def _skeleton(mask: Mask) -> Mask:
    """Zhang-Suen thinning restricted to foreground pixels."""
    height = len(mask)
    width = len(mask[0]) if height else 0
    img = [[1 if mask[y][x] else 0 for x in range(width)] for y in range(height)]
    active = {(x, y) for y in range(height) for x in range(width) if img[y][x]}

    def ring(x: int, y: int) -> list[int]:
        # P2..P9 clockwise from north.
        return [
            img[y + dy][x + dx] if 0 <= x + dx < width and 0 <= y + dy < height else 0
            for dx, dy in _NEIGHBOURS
        ]

    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            remove: list[Pixel] = []
            for x, y in active:
                p = ring(x, y)
                count = sum(p)
                if count < 2 or count > 6:
                    continue
                transitions = sum(1 for i in range(8) if p[i] == 0 and p[(i + 1) % 8] == 1)
                if transitions != 1:
                    continue
                p2, p4, p6, p8 = p[0], p[2], p[4], p[6]
                if step == 0:
                    if p2 * p4 * p6 or p4 * p6 * p8:
                        continue
                else:
                    if p2 * p4 * p8 or p2 * p6 * p8:
                        continue
                remove.append((x, y))
            for x, y in remove:
                img[y][x] = 0
                active.discard((x, y))
            changed = changed or bool(remove)
    return [[bool(img[y][x]) for x in range(width)] for y in range(height)]


def _filter_components(mask: Mask) -> Mask:
    height = len(mask)
    width = len(mask[0]) if height else 0
    keep: Mask = [[False] * width for _ in range(height)]
    min_px = int(METHOD_CONSTANTS["min_component_px"])
    max_width = float(METHOD_CONSTANTS["max_mean_width_px"])
    min_elong = float(METHOD_CONSTANTS["min_elongation"])
    for pixels in _components(mask):
        if len(pixels) < min_px:
            continue
        xs = [p[0] for p in pixels]
        ys = [p[1] for p in pixels]
        x0, y0 = min(xs), min(ys)
        sub = [[False] * (max(xs) - x0 + 1) for _ in range(max(ys) - y0 + 1)]
        for x, y in pixels:
            sub[y - y0][x - x0] = True
        centerline = sum(sum(1 for v in row if v) for row in _skeleton(sub))
        if centerline == 0:
            continue
        mean_width = len(pixels) / centerline
        elongation = centerline / max(1.0, mean_width)
        if mean_width > max_width or elongation < min_elong:
            continue
        for x, y in pixels:
            keep[y][x] = True
    return keep


# ---------------------------------------------------------------------------
# Stage 4: skeleton graph, pruning, bridging
# ---------------------------------------------------------------------------


def _crossing_number(skel: Mask, x: int, y: int) -> int:
    """Number of separate skeleton branches leaving pixel (x, y).

    Unlike the raw neighbour count this is 2 on a stair-step corner, so a
    diagonal staircase is not mistaken for a junction.
    """
    height = len(skel)
    width = len(skel[0]) if height else 0
    ring = [
        bool(0 <= x + dx < width and 0 <= y + dy < height and skel[y + dy][x + dx])
        for dx, dy in _NEIGHBOURS
    ]
    if not any(ring):
        return 0
    return sum(1 for i in range(8) if ring[i] and not ring[(i + 1) % 8])


def _trace_segments(skel: Mask) -> list[list[Pixel]]:
    """Split a skeleton into pixel chains between termini and junctions."""
    height = len(skel)
    width = len(skel[0]) if height else 0
    on = {(x, y) for y in range(height) for x in range(width) if skel[y][x]}
    nodes = {p for p in on if _crossing_number(skel, *p) != 2}

    def neighbours(p: Pixel) -> list[Pixel]:
        return [(p[0] + dx, p[1] + dy) for dx, dy in _NEIGHBOURS if (p[0] + dx, p[1] + dy) in on]

    visited_edges: set[tuple[Pixel, Pixel]] = set()
    segments: list[list[Pixel]] = []
    for start in sorted(nodes, key=lambda p: (p[1], p[0])):
        for nxt in neighbours(start):
            if (start, nxt) in visited_edges:
                continue
            chain = [start, nxt]
            visited_edges.add((start, nxt))
            visited_edges.add((nxt, start))
            prev, cur = start, nxt
            in_chain = {start, nxt}
            while cur not in nodes:
                options = [
                    n
                    for n in neighbours(cur)
                    if n != prev and n not in in_chain and (cur, n) not in visited_edges
                ]
                if not options:
                    break
                # Prefer 4-connected steps to keep chains thin and ordered.
                options.sort(key=lambda n: abs(n[0] - cur[0]) + abs(n[1] - cur[1]))
                step = options[0]
                visited_edges.add((cur, step))
                visited_edges.add((step, cur))
                chain.append(step)
                in_chain.add(step)
                prev, cur = cur, step
            segments.append(chain)
    # Closed loops have no nodes; pick them up so they are not lost.
    covered = {p for seg in segments for p in seg}
    for p in sorted(on - covered, key=lambda q: (q[1], q[0])):
        if p in covered:
            continue
        chain = [p]
        covered.add(p)
        cur = p
        while True:
            options = [n for n in neighbours(cur) if n not in covered]
            if not options:
                break
            cur = options[0]
            covered.add(cur)
            chain.append(cur)
        if len(chain) > 1:
            segments.append(chain)
    return segments


def _prune_spurs(skel: Mask) -> Mask:
    """Remove short branches that end in a terminus at a junction."""
    limit = int(METHOD_CONSTANTS["spur_prune_px"])
    pruned = [row[:] for row in skel]
    for _ in range(2):
        changed = False
        for seg in _trace_segments(pruned):
            if len(seg) > limit:
                continue
            ends = (seg[0], seg[-1])
            kinds = [_crossing_number(pruned, *p) for p in ends]
            if 1 in kinds and any(k >= 3 for k in kinds):
                for x, y in seg:
                    if _crossing_number(pruned, x, y) < 3:
                        pruned[y][x] = False
                changed = True
        if not changed:
            break
    return pruned


def _length(points: list[Pixel] | list[tuple[float, float]]) -> float:
    return sum(
        math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1])
        for i in range(len(points) - 1)
    )


def _direction(chain: list[Pixel], at_start: bool, span: int = 10) -> tuple[float, float]:
    """Unit vector pointing outward from a chain end."""
    if at_start:
        tip, back = chain[0], chain[min(span, len(chain) - 1)]
    else:
        tip, back = chain[-1], chain[max(0, len(chain) - 1 - span)]
    dx, dy = tip[0] - back[0], tip[1] - back[1]
    norm = math.hypot(dx, dy) or 1.0
    return dx / norm, dy / norm


def _merge_chains(chains: list[list[Pixel]]) -> tuple[list[list[Pixel]], list[list[bool]]]:
    """Greedily bridge chain termini across short, aligned gaps.

    Returns merged chains and, per point, whether that point lies on an
    inferred (bridged) span rather than observed track.
    """
    max_gap = float(METHOD_CONSTANTS["bridge_max_gap_px"])
    max_angle = math.radians(float(METHOD_CONSTANTS["bridge_max_angle_deg"]))
    items: list[tuple[list[Pixel], list[bool]]] = [(c, [False] * len(c)) for c in chains]

    while True:
        best: tuple[float, int, bool, int, bool] | None = None
        for i, (a, _) in enumerate(items):
            for a_start in (True, False):
                pa = a[0] if a_start else a[-1]
                da = _direction(a, a_start)
                for j, (b, _) in enumerate(items):
                    if j == i:
                        continue
                    for b_start in (True, False):
                        pb = b[0] if b_start else b[-1]
                        gx, gy = pb[0] - pa[0], pb[1] - pa[1]
                        gap = math.hypot(gx, gy)
                        if gap == 0 or gap > max_gap:
                            continue
                        db = _direction(b, b_start)
                        ux, uy = gx / gap, gy / gap
                        # Both ends must point across the gap at each other.
                        if math.acos(max(-1.0, min(1.0, da[0] * ux + da[1] * uy))) > max_angle:
                            continue
                        if math.acos(max(-1.0, min(1.0, -(db[0] * ux + db[1] * uy)))) > max_angle:
                            continue
                        if best is None or gap < best[0]:
                            best = (gap, i, a_start, j, b_start)
        if best is None:
            break
        _, i, a_start, j, b_start = best
        a, fa = items[i]
        b, fb = items[j]
        if a_start:
            a, fa = a[::-1], fa[::-1]
        if not b_start:
            b, fb = b[::-1], fb[::-1]
        pa, pb = a[-1], b[0]
        steps = max(abs(pb[0] - pa[0]), abs(pb[1] - pa[1]))
        bridge = [
            (round(pa[0] + (pb[0] - pa[0]) * t / steps), round(pa[1] + (pb[1] - pa[1]) * t / steps))
            for t in range(1, steps)
        ]
        merged = a + bridge + b
        flags = fa + [True] * len(bridge) + fb
        items = [item for k, item in enumerate(items) if k not in (i, j)]
        items.append((merged, flags))
    return [c for c, _ in items], [f for _, f in items]


def _simplify(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """Douglas-Peucker polyline simplification."""
    if len(points) < 3:
        return points
    (x0, y0), (x1, y1) = points[0], points[-1]
    seg = math.hypot(x1 - x0, y1 - y0)
    best_i, best_d = 0, -1.0
    for i in range(1, len(points) - 1):
        px, py = points[i]
        if seg == 0:
            d = math.hypot(px - x0, py - y0)
        else:
            d = abs((x1 - x0) * (y0 - py) - (x0 - px) * (y1 - y0)) / seg
        if d > best_d:
            best_i, best_d = i, d
    if best_d <= tolerance:
        return [points[0], points[-1]]
    left = _simplify(points[: best_i + 1], tolerance)
    right = _simplify(points[best_i:], tolerance)
    return left[:-1] + right


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _flank_vegetation_fraction(
    score: Grid,
    samples: list[tuple[int, int, float, float]],
    mean_width: float,
) -> float:
    """Fraction of flank probes, both sides of the track, that are not bare soil."""
    height = len(score)
    width = len(score[0]) if height else 0
    offset = mean_width / 2.0 + float(METHOD_CONSTANTS["flank_offset_widths"]) * mean_width
    limit = float(METHOD_CONSTANTS["flank_max_soil_score"])
    vegetated = probed = 0
    for x, y, ux, uy in samples:
        nx, ny = -uy, ux
        for sign in (1, -1):
            px = round(x + sign * nx * offset)
            py = round(y + sign * ny * offset)
            if not (0 <= px < width and 0 <= py < height):
                continue
            probed += 1
            vegetated += int(score[py][px] <= limit)
    return vegetated / probed if probed else 0.0


def _local_width(mask: Mask, x: int, y: int, direction: tuple[float, float], limit: int = 15) -> int:
    """Count mask pixels across the track, perpendicular to ``direction``."""
    height = len(mask)
    width = len(mask[0]) if height else 0
    nx, ny = -direction[1], direction[0]
    count = 1
    for sign in (1, -1):
        for step in range(1, limit):
            px = round(x + sign * nx * step)
            py = round(y + sign * ny * step)
            if not (0 <= px < width and 0 <= py < height and mask[py][px]):
                break
            count += 1
    return count


def trace_dirt_paths_in_image(
    image: Image.Image,
    *,
    roi: tuple[int, int, int, int] | None = None,
    source_sha256: str = "",
    source_path: str = "",
) -> DirtPathTraceResult:
    """Trace dirt-path candidates in an already opened image.

    ``roi`` is ``(x0, y0, x1, y1)`` in source pixels; pixels outside it are
    ignored (use it to exclude screenshot chrome such as map timelines).
    """
    rgb = image.convert("RGB")
    width, height = rgb.size
    if roi is not None:
        x0, y0, x1, y1 = roi
        x0, x1 = max(0, min(x0, width)), max(0, min(x1, width))
        y0, y1 = max(0, min(y0, height)), max(0, min(y1, height))
        if x1 - x0 < 2 or y1 - y0 < 2:
            raise ValueError(f"roi {roi!r} leaves no area inside a {width}x{height} image")
        roi = (x0, y0, x1, y1)
        rgb = rgb.crop(roi)
        offset_x, offset_y = float(x0), float(y0)
    else:
        offset_x = offset_y = 0.0
    cw, ch = rgb.size
    aw, ah = _analysis_size(cw, ch, int(METHOD_CONSTANTS["analysis_max_pixels"]))
    if (aw, ah) != rgb.size:
        rgb = rgb.resize((aw, ah), Image.Resampling.BILINEAR)
    scale_x, scale_y = cw / aw, ch / ah

    score: Grid = [[0.0] * aw for _ in range(ah)]
    for idx, (r, g, b) in enumerate(_pixels(rgb)):
        y, x = divmod(idx, aw)
        score[y][x] = soil_score(r, g, b)

    raw_mask, contrast = _ribbon_mask(score)
    mask = _filter_components(raw_mask)
    skel = _prune_spurs(_skeleton(mask))

    min_len = float(METHOD_CONSTANTS["min_path_length_px"])
    chains = [c for c in _trace_segments(skel) if len(c) >= 3]
    merged, inferred_flags = _merge_chains(chains)

    weights = METHOD_CONSTANTS["confidence_weights"]
    saturation = float(METHOD_CONSTANTS["confidence_length_saturation_px"])
    paths: list[TracedPath] = []
    candidates = sorted(
        zip(merged, inferred_flags, strict=True),
        key=lambda item: (-len(item[0]), item[0][0][1], item[0][0][0]),
    )
    for chain, flags in candidates:
        length_a = _length(chain)
        if length_a < min_len:
            continue
        observed = [p for p, inferred in zip(chain, flags, strict=True) if not inferred]
        observed_fraction = len(observed) / len(chain)
        samples: list[tuple[int, int, float, float]] = []
        widths: list[int] = []
        contrasts: list[float] = []
        for k in range(0, len(chain), 3):
            if flags[k]:
                continue
            x, y = chain[k]
            lo, hi = max(0, k - 4), min(len(chain) - 1, k + 4)
            dx, dy = chain[hi][0] - chain[lo][0], chain[hi][1] - chain[lo][1]
            norm = math.hypot(dx, dy) or 1.0
            samples.append((x, y, dx / norm, dy / norm))
            widths.append(_local_width(mask, x, y, (dx / norm, dy / norm)))
            contrasts.append(contrast[y][x])
        if not widths:
            continue
        mean_w = sum(widths) / len(widths)
        flank_vegetation = _flank_vegetation_fraction(score, samples, mean_w)
        if flank_vegetation < float(METHOD_CONSTANTS["min_flank_vegetation_fraction"]):
            continue
        width_cv = math.sqrt(sum((w - mean_w) ** 2 for w in widths) / len(widths)) / max(mean_w, 1e-9)
        mean_contrast = sum(contrasts) / len(contrasts)
        chord = math.hypot(chain[-1][0] - chain[0][0], chain[-1][1] - chain[0][1])
        sinuosity = length_a / chord if chord > 0 else float("inf")

        components = {
            "length": _clamp01(length_a / saturation),
            "surface_contrast": _clamp01(mean_contrast / 0.25),
            "width_consistency": _clamp01(1.0 - width_cv),
            "observed_fraction": _clamp01(observed_fraction),
            "flank_vegetation": _clamp01(flank_vegetation),
        }
        confidence = round(sum(weights[name] * value for name, value in components.items()), 4)

        source_points = [
            ((x + 0.5) * scale_x + offset_x, (y + 0.5) * scale_y + offset_y) for x, y in chain
        ]
        polyline = _simplify(source_points, tolerance=1.0 * max(scale_x, scale_y))
        mean_scale = (scale_x + scale_y) / 2.0
        inferred_spans = _spans(source_points, flags)
        paths.append(
            TracedPath(
                path_id=f"DP-{len(paths) + 1:03d}",
                candidate_class=CANDIDATE_CLASS,
                polyline_px=tuple((round(x, 1), round(y, 1)) for x, y in polyline),
                length_px=round(length_a * mean_scale, 1),
                mean_width_px=round(mean_w * mean_scale, 2),
                width_consistency=round(components["width_consistency"], 4),
                sinuosity=round(sinuosity, 3) if math.isfinite(sinuosity) else None,
                mean_surface_contrast=round(mean_contrast, 4),
                observed_fraction=round(observed_fraction, 4),
                inferred_spans_px=inferred_spans,
                confidence=confidence,
                confidence_components={k: round(v, 4) for k, v in components.items()},
            )
        )

    nodes = _graph_nodes(paths)
    mask_fraction = sum(sum(1 for v in row if v) for row in mask) / max(1, aw * ah)
    return DirtPathTraceResult(
        schema_version="satim.paths.dirt_path_trace.v0.1",
        method_version=METHOD_VERSION,
        method_constants=_stamp_constants(),
        source_sha256=source_sha256,
        source_path=source_path,
        width_px=width,
        height_px=height,
        analysis_width_px=aw,
        analysis_height_px=ah,
        roi_px=roi,
        path_pixel_fraction=round(mask_fraction, 6),
        paths=tuple(paths),
        nodes=nodes,
        total_length_px=round(sum(p.length_px for p in paths), 1),
        review_required=True,
        limitations=LIMITATIONS,
    )


def _spans(points: list[tuple[float, float]], flags: list[bool]) -> tuple[tuple[tuple[float, float], tuple[float, float]], ...]:
    spans: list[tuple[tuple[float, float], tuple[float, float]]] = []
    start: int | None = None
    for i, flag in enumerate(flags + [False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            a = points[max(0, start - 1)]
            b = points[min(len(points) - 1, i)]
            spans.append(((round(a[0], 1), round(a[1], 1)), (round(b[0], 1), round(b[1], 1))))
            start = None
    return tuple(spans)


def _graph_nodes(paths: list[TracedPath]) -> tuple[PathNode, ...]:
    """Termini, plus junctions where a path end meets another path."""
    tolerance = 12.0
    nodes: list[PathNode] = []
    ends: list[tuple[str, tuple[float, float]]] = []
    for path in paths:
        ends.append((path.path_id, path.polyline_px[0]))
        ends.append((path.path_id, path.polyline_px[-1]))
    for path_id, point in ends:
        touching = sorted(
            {
                other.path_id
                for other in paths
                if other.path_id != path_id and _distance_to_polyline(point, other.polyline_px) <= tolerance
            }
        )
        if touching:
            kind = "JUNCTION"
            members = tuple(sorted({path_id, *touching}))
        else:
            kind = "TERMINUS"
            members = (path_id,)
        nodes.append(
            PathNode(
                node_id=f"N-{len(nodes) + 1:03d}",
                kind=kind,
                point_px=(round(point[0], 1), round(point[1], 1)),
                path_ids=members,
            )
        )
    return tuple(nodes)


def _distance_to_polyline(point: tuple[float, float], line: tuple[tuple[float, float], ...]) -> float:
    best = float("inf")
    px, py = point
    for (x0, y0), (x1, y1) in zip(line, line[1:], strict=False):
        dx, dy = x1 - x0, y1 - y0
        seg2 = dx * dx + dy * dy
        t = 0.0 if seg2 == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / seg2))
        best = min(best, math.hypot(px - (x0 + t * dx), py - (y0 + t * dy)))
    return best


def _stamp_constants() -> dict[str, Any]:
    stamped = dict(METHOD_CONSTANTS)
    stamped["confidence_weights"] = dict(METHOD_CONSTANTS["confidence_weights"])
    return stamped


def trace_dirt_paths(
    path: str | Path,
    *,
    roi: tuple[int, int, int, int] | None = None,
) -> DirtPathTraceResult:
    """Trace dirt-path candidates in the image file at ``path``."""
    image_path = Path(path)
    data = image_path.read_bytes()
    with Image.open(image_path) as opened:
        return trace_dirt_paths_in_image(
            opened,
            roi=roi,
            source_sha256=hashlib.sha256(data).hexdigest(),
            source_path=str(image_path),
        )


def render_overlay(
    image: Image.Image,
    result: DirtPathTraceResult,
    *,
    color: tuple[int, int, int] = (230, 40, 20),
    inferred_color: tuple[int, int, int] = (255, 200, 0),
) -> Image.Image:
    """Draw traced centerlines over ``image`` (observed red, inferred yellow)."""
    from PIL import ImageDraw

    out = image.convert("RGB").copy()
    draw = ImageDraw.Draw(out)
    line_width = max(3, round(max(out.size) / 300))
    for path in result.paths:
        draw.line(list(path.polyline_px), fill=color, width=line_width, joint="curve")
        for a, b in path.inferred_spans_px:
            draw.line([a, b], fill=inferred_color, width=line_width)
    radius = line_width * 1.5
    for node in result.nodes:
        x, y = node.point_px
        fill = (255, 255, 255) if node.kind == "JUNCTION" else color
        draw.ellipse([x - radius, y - radius, x + radius, y + radius], fill=fill, outline=(0, 0, 0))
    return out
