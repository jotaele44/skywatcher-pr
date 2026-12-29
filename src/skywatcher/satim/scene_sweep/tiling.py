"""Split the map area of an image into overlapping views for the sweep.

Views are deterministic for an image and TILING_VERSION, so a saved result that names
``tile_r0_c1`` can be placed back on the source image later.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from fr24.rlsm_playhead import ScreenState

TILING_VERSION = "satim.scene_sweep.tiling.v0.1"

# A view of at most 39 x 39 patches of 28 px fits every current vision tier without a
# server-side resize, so returned pixel coordinates need no correction.
_PATCH = 28
_MAX_EDGE = _PATCH * 39
_MAX_PATCHES = 1521
_TILE = 800
_OVERLAP = 200
MAX_TILES = 12


@dataclass(frozen=True)
class View:
    view_id: str
    box: tuple[int, int, int, int]  # source pixels
    size: tuple[int, int]  # pixels sent to the model
    image: Image.Image = field(repr=False, compare=False)

    def to_source(self, x: float, y: float) -> tuple[float, float]:
        x0, y0, x1, y1 = self.box
        width, height = self.size
        x = min(max(x, 0), width)
        y = min(max(y, 0), height)
        return round(x0 + x * (x1 - x0) / width, 1), round(y0 + y * (y1 - y0) / height, 1)

    def to_dict(self) -> dict[str, Any]:
        return {"view_id": self.view_id, "box_px": list(self.box), "size_px": list(self.size)}


def _fit(width: int, height: int) -> tuple[int, int]:
    """Largest size with the same aspect that stays within the patch budget."""
    scale = min(_MAX_EDGE / max(width, height), 2.0)
    while True:
        w, h = max(1, int(width * scale)), max(1, int(height * scale))
        if math.ceil(w / _PATCH) * math.ceil(h / _PATCH) <= _MAX_PATCHES:
            return w, h
        scale *= 0.98


def _starts(length: int, tile: int) -> list[int]:
    if length <= tile:
        return [0]
    count = math.ceil((length - tile) / (tile - _OVERLAP)) + 1
    return [round(i * (length - tile) / (count - 1)) for i in range(count)]


def make_views(image: Image.Image, state: ScreenState) -> list[View]:
    """One whole-map view plus overlapping tiles. App chrome is blacked out.

    The returned images are fresh RGB copies: no EXIF, GPS or other source metadata.
    """
    x0, y0, x1, y1 = state.viewport
    clean = Image.new("RGB", image.size)
    clean.paste(image.convert("RGB"))
    for box in state.occlusions:
        clean.paste((0, 0, 0), box)

    def view(view_id: str, box: tuple[int, int, int, int]) -> View:
        size = _fit(box[2] - box[0], box[3] - box[1])
        return View(view_id, box, size, clean.crop(box).resize(size, Image.Resampling.LANCZOS))

    views = [view("whole_map", (x0, y0, x1, y1))]
    tile = _TILE
    while True:
        rows, cols = _starts(y1 - y0, tile), _starts(x1 - x0, tile)
        if len(rows) * len(cols) <= MAX_TILES:
            break
        tile = round(tile * 1.25)
    if len(rows) * len(cols) > 1:
        for r, top in enumerate(rows):
            for c, left in enumerate(cols):
                box = (x0 + left, y0 + top, min(x1, x0 + left + tile), min(y1, y0 + top + tile))
                views.append(view(f"tile_r{r}_c{c}", box))
    return views
