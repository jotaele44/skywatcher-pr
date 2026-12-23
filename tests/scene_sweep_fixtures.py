"""Synthetic FR24-like frames for the scene-sweep tests. No real screenshot is used."""

from __future__ import annotations

import random

from PIL import Image, ImageDraw, ImageFilter

SIZE = (1170, 2532)
PANEL_TOP = 1340
TANKS = ((300, 700, 440, 840), (460, 760, 600, 900))
POOL = (800, 1000, 900, 1100)
TRACK = [(120, 1338), (300, 640), (420, 300)]
PANEL_TEXT = (
    "N12345 B505 BAROMETRIC ALT. 1,550 ft GROUND SPEED 120 mph REG. N12345 "
    "Wed, Jan 7, 2026 | 10:03 AM UTC -04:00"
)


def ground(size=SIZE, seed=7) -> Image.Image:
    rng = random.Random(seed)
    small = Image.new("RGB", (size[0] // 6, size[1] // 6))
    small.putdata(
        [(50 + (n := rng.randrange(18)), 66 + n, 44 + n) for _ in range(small.width * small.height)]
    )
    return small.resize(size, Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(1))


def frame(*, icon=False, track=True, panel=True) -> Image.Image:
    image = ground()
    draw = ImageDraw.Draw(image)
    for box in TANKS:
        draw.ellipse(box, fill=(214, 214, 216))
    draw.ellipse(POOL, fill=(70, 160, 175))
    if track:
        draw.line(TRACK, fill=(200, 255, 40), width=14, joint="curve")
    if icon:  # an elongated red-orange shape lying across the line
        draw.ellipse((325, 520, 361, 604), fill=(232, 92, 40))
    draw.ellipse((950, 400, 1000, 450), fill=(235, 130, 50))  # a map pin
    if panel:
        draw.rectangle((0, PANEL_TOP, SIZE[0], round(SIZE[1] * 0.95)), fill=(57, 57, 57))
        for y in range(PANEL_TOP + 50, 2380, 90):
            draw.rectangle((60, y, 700, y + 30), fill=(230, 230, 230))
        draw.rectangle((720, PANEL_TOP, 1170, PANEL_TOP + 180), fill=(200, 40, 30))
    return image


def raw(box, element="VAE-INF-009", *, view="whole_map", path=(), shape="CIRCULAR", **extra) -> dict:
    return {
        "view_id": view,
        "box": list(box),
        "path": [list(point) for point in path],
        "element_id": element,
        "label": "Round pale structure",
        "shape": shape,
        "visible_evidence": ["Circular outline"],
        "ordinary_explanations": ["Municipal water tank"],
        "ruled_out": [],
        "partly_hidden": False,
        "setting": "NON_RESIDENTIAL",
        "confidence": "HIGH",
        **extra,
    }


def in_view(view, box):
    """Source-pixel box to pixels of ``view``."""
    x0, y0, x1, y1 = view.box
    sx, sy = view.size[0] / (x1 - x0), view.size[1] / (y1 - y0)
    return [(box[0] - x0) * sx, (box[1] - y0) * sy, (box[2] - x0) * sx, (box[3] - y0) * sy]


def path_in_view(view, points):
    return [in_view(view, (x, y, x, y))[:2] for x, y in points]
