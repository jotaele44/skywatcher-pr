"""SATIM dirt-path tracing among vegetation (skywatcher.satim.paths)."""

from __future__ import annotations

import hashlib
import json
import math
import random
from pathlib import Path

import jsonschema
from PIL import Image, ImageDraw

from satim_linear_corridor import CorridorObservation, score_corridor_observation
from skywatcher.satim.paths import (
    CANDIDATE_CLASS,
    corridor_signals,
    render_overlay,
    soil_score,
    trace_dirt_paths,
    trace_dirt_paths_in_image,
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads(
    (ROOT / "schemas/satim_dirt_path_trace_v0_1.schema.json").read_text(encoding="utf-8")
)

FOREST = (40, 62, 38)
SOIL = (150, 124, 98)


def _forest(width: int, height: int, seed: int = 7) -> Image.Image:
    """Noisy green canopy with darker crowns, deterministic per seed."""
    rng = random.Random(seed)
    image = Image.new("RGB", (width, height), FOREST)
    draw = ImageDraw.Draw(image)
    for _ in range(width * height // 60):
        x, y = rng.randrange(width), rng.randrange(height)
        r = rng.randint(3, 9)
        shade = rng.randint(-14, 22)
        draw.ellipse(
            [x - r, y - r, x + r, y + r],
            fill=(FOREST[0] + shade, FOREST[1] + shade + 6, FOREST[2] + shade // 2),
        )
    return image


def _winding_track(width: int, height: int) -> list[tuple[float, float]]:
    return [
        (width * 0.5 + width * 0.22 * math.sin(t / 40.0), 20 + t)
        for t in range(0, height - 40, 4)
    ]


def _distance(point: tuple[float, float], line: list[tuple[float, float]]) -> float:
    return min(math.hypot(point[0] - x, point[1] - y) for x, y in line)


def test_soil_score_separates_soil_from_vegetation():
    assert soil_score(*SOIL) > 0.3
    assert soil_score(*FOREST) == 0.0
    assert soil_score(90, 140, 70) == 0.0  # light green grass
    assert soil_score(10, 8, 6) == 0.0  # deep shadow
    assert soil_score(200, 200, 200) < 0.05  # neutral grey roof


def test_traces_a_winding_track_through_forest():
    image = _forest(320, 420)
    track = _winding_track(320, 420)
    ImageDraw.Draw(image).line(track, fill=SOIL, width=6, joint="curve")

    result = trace_dirt_paths_in_image(image)

    assert result.terminal_state == "DIRT_PATH_CANDIDATES_TRACED"
    best = result.paths[0]
    assert best.candidate_class == CANDIDATE_CLASS
    assert best.length_px > 0.8 * (420 - 40)
    assert 3.0 <= best.mean_width_px <= 12.0
    # Every traced vertex lies on the drawn track.
    assert max(_distance(p, track) for p in best.polyline_px) < 6.0
    assert best.confidence >= 0.6
    assert result.review_required


def test_plain_forest_yields_no_path():
    result = trace_dirt_paths_in_image(_forest(240, 240, seed=3))
    assert result.terminal_state == "NO_DIRT_PATH_TRACED"
    assert result.paths == ()


def test_broad_bare_ground_is_not_a_path():
    image = _forest(300, 300)
    ImageDraw.Draw(image).rectangle([60, 60, 240, 240], fill=SOIL)
    result = trace_dirt_paths_in_image(image)
    assert result.paths == ()


def test_canopy_gap_is_bridged_and_reported_as_inferred():
    image = _forest(160, 420, seed=11)
    draw = ImageDraw.Draw(image)
    draw.line([(80, 20), (80, 400)], fill=SOIL, width=6)
    draw.ellipse([71, 201, 89, 219], fill=(30, 52, 30))  # tree crown over the track

    result = trace_dirt_paths_in_image(image)

    assert len(result.paths) == 1
    path = result.paths[0]
    assert path.inferred_spans_px, "the occluded span must be flagged as inferred"
    assert path.observed_fraction < 1.0
    for a, b in path.inferred_spans_px:
        assert 180 <= (a[1] + b[1]) / 2 <= 240


def test_junction_detected_where_tracks_meet():
    image = _forest(320, 320, seed=5)
    draw = ImageDraw.Draw(image)
    draw.line([(160, 15), (160, 305)], fill=SOIL, width=6)
    draw.line([(160, 160), (305, 230)], fill=SOIL, width=6)

    result = trace_dirt_paths_in_image(image)

    kinds = {node.kind for node in result.nodes}
    assert "JUNCTION" in kinds
    assert "TERMINUS" in kinds


def test_roi_excludes_region_and_keeps_source_coordinates():
    image = _forest(320, 420)
    track = _winding_track(320, 420)
    ImageDraw.Draw(image).line(track, fill=SOIL, width=6, joint="curve")

    full = trace_dirt_paths_in_image(image)
    clipped = trace_dirt_paths_in_image(image, roi=(0, 200, 320, 420))

    assert clipped.roi_px == (0, 200, 320, 420)
    assert all(p[1] >= 200 - 1 for path in clipped.paths for p in path.polyline_px)
    assert clipped.total_length_px < full.total_length_px
    assert max(_distance(p, track) for p in clipped.paths[0].polyline_px) < 6.0


def test_file_result_conforms_to_schema_with_provenance(tmp_path):
    image = _forest(320, 420)
    ImageDraw.Draw(image).line(_winding_track(320, 420), fill=SOIL, width=6, joint="curve")
    src = tmp_path / "scene.png"
    image.save(src)

    result = trace_dirt_paths(src)
    payload = json.loads(json.dumps(result.to_dict()))

    jsonschema.validate(payload, SCHEMA)
    assert payload["source"]["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert payload["method_constants"]["analysis_max_pixels"] > 0
    # Empty results conform too.
    jsonschema.validate(trace_dirt_paths_in_image(_forest(120, 120)).to_dict(), SCHEMA)


def test_render_overlay_marks_traced_pixels():
    image = _forest(160, 300)
    ImageDraw.Draw(image).line([(80, 20), (80, 280)], fill=SOIL, width=6)
    result = trace_dirt_paths_in_image(image)
    overlay = render_overlay(image, result)
    assert overlay.size == image.size
    r, g, b = overlay.getpixel((80, 150))
    assert r > 200 and g < 80


def test_traced_path_scores_through_linear_corridor_engine():
    image = _forest(320, 420)
    ImageDraw.Draw(image).line(_winding_track(320, 420), fill=SOIL, width=6, joint="curve")
    result = trace_dirt_paths_in_image(image)
    path = result.paths[0]

    signals = corridor_signals(path, result)
    assert all(0.0 <= v <= 1.0 for v in signals.values())
    assert "VISIBLE_ASSET_SUPPORT" not in signals  # not observable: omitted, not zero

    score = score_corridor_observation(
        CorridorObservation(corridor_id=path.path_id, grid_id="TEST", source_id="SYNTHETIC", signals=signals)
    )
    assert score.classes == ("ACCESS_CORRIDOR",)
    assert score.original_corridor_score > 0.4
