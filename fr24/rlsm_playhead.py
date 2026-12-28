"""RLSM screen state for FR24 playback screenshots: map area, track, icon, playhead.

The FR24 side panel (altitude, ground speed, playback clock) describes the aircraft
*icon at the playhead*, not the ground the map happens to be showing. A user can pan
the map tens of kilometres away and the panel does not change. This module therefore
attaches panel readings to the visible ground only when the aircraft icon itself is
confirmed inside the visible map area; otherwise the readings are returned unbound
with ``PANEL_NOT_AT_VIEWPORT``.

``fr24/rlsm_zones.py`` uses fixed fractions, but the aircraft card and the playback
panel open and close, so the bottom of the map is measured per image here.

Pillow only: no OCR engine, numpy or OpenCV is needed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageChops, ImageFilter, ImageOps

from fr24.ocr_parse import parse_record
from fr24.rlsm_aircraft_markers import estimate_rotation

METHOD_VERSION = "rlsm.playhead.v0.1.0"

PANEL_AT_VIEWPORT = "PANEL_AT_VIEWPORT"
PANEL_NOT_AT_VIEWPORT = "PANEL_NOT_AT_VIEWPORT"
NO_PANEL_READING = "NO_PANEL_READING"

Box = tuple[int, int, int, int]  # x0, y0, x1, y1 (exclusive), source pixels

# Provisional, stamped by METHOD_VERSION. Measured on 1170x2532 dark-theme frames.
_PANEL_SEARCH_FROM = 0.30
_PANEL_ROW_FRACTION = 0.85
_PANEL_MIN_ROWS = 0.0045  # of image height, per flat run
_PANEL_MIN_RUNS = 3
_PANEL_RUN_WINDOW = 0.22  # the runs must fall within this share of the height
_PHONE_ASPECT = 1.9
_STATUS_BAR = 0.05
# FR24 logo and share button, as fractions of (width, height).
_CHROME = ((0.25, 0.055, 0.83, 0.115), (0.88, 0.055, 1.0, 0.10))
_GRID = 4  # track and icon components are found on a 1/4-scale mask


@dataclass(frozen=True)
class ScreenState:
    width: int
    height: int
    profile: str  # FR24_PANEL | PHONE_NO_PANEL | PLAIN_IMAGE
    viewport: Box
    occlusions: tuple[Box, ...]
    icon: Box | None
    icon_method: str | None
    has_track: bool
    track_mask: Image.Image = field(repr=False, compare=False)  # "L", source size

    def in_map(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.viewport
        if not (x0 <= x < x1 and y0 <= y < y1):
            return False
        return not any(a <= x < c and b <= y < d for a, b, c, d in self.occlusions)

    def to_dict(self) -> dict[str, Any]:
        return {
            "method_version": METHOD_VERSION,
            "width_px": self.width,
            "height_px": self.height,
            "profile": self.profile,
            "viewport_px": list(self.viewport),
            "occlusions_px": [list(box) for box in self.occlusions],
            "aircraft_icon": (
                {"box_px": list(self.icon), "method": self.icon_method} if self.icon else None
            ),
            "track_visible": self.has_track,
        }


def _lut(lo: int, hi: int) -> list[int]:
    return [255 if lo <= value <= hi else 0 for value in range(256)]


def _hsv_mask(hsv: tuple[Image.Image, ...], hue: tuple[float, float], sat: float, val: float) -> Image.Image:
    h, s, v = hsv
    mask = h.point(_lut(round(hue[0] * 255 / 360), round(hue[1] * 255 / 360)))
    mask = ImageChops.multiply(mask, s.point(_lut(round(sat * 255), 255)))
    return ImageChops.multiply(mask, v.point(_lut(round(val * 255), 255)))


def _panel_top(image: Image.Image) -> int | None:
    """First row of the FR24 card/panel: flat, neutral dark-grey rows in several runs."""
    width, height = image.size
    # The aircraft photo sits at the right of the card, so test the left 60%.
    strip = image.crop((round(width * 0.02), 0, round(width * 0.6), height))
    r, g, b = strip.split()
    spread = ImageChops.lighter(ImageChops.difference(r, g), ImageChops.difference(g, b))
    flat = ImageChops.multiply(spread.point(_lut(0, 8)), g.point(_lut(40, 68)))
    rows = flat.resize((1, height), Image.Resampling.BOX).tobytes()
    need = round(_PANEL_ROW_FRACTION * 255)
    min_rows = max(4, round(height * _PANEL_MIN_ROWS))
    runs: list[int] = []
    start: int | None = None
    for y in range(round(height * _PANEL_SEARCH_FROM), height + 1):
        on = y < height and rows[y] >= need
        if on and start is None:
            start = y
        elif not on and start is not None:
            if y - start >= min_rows:
                runs.append(start)
            start = None
    for index in range(len(runs) - _PANEL_MIN_RUNS + 1):
        if runs[index + _PANEL_MIN_RUNS - 1] - runs[index] <= height * _PANEL_RUN_WINDOW:
            return runs[index]
    return None


def _components(mask: Image.Image) -> list[tuple[Box, int, list[int]]]:
    """8-connected components of a small "L" mask as (box, area, pixel indexes)."""
    width, height = mask.size
    data = bytearray(mask.tobytes())
    found = []
    for seed in range(len(data)):
        if not data[seed]:
            continue
        data[seed] = 0
        stack, pixels = [seed], []
        while stack:
            index = stack.pop()
            pixels.append(index)
            x, y = index % width, index // width
            for ny in range(max(0, y - 1), min(height, y + 2)):
                for nx in range(max(0, x - 1), min(width, x + 2)):
                    neighbour = ny * width + nx
                    if data[neighbour]:
                        data[neighbour] = 0
                        stack.append(neighbour)
        xs = [i % width for i in pixels]
        ys = [i // width for i in pixels]
        found.append(((min(xs), min(ys), max(xs) + 1, max(ys) + 1), len(pixels), pixels))
    return found


def _shrink(mask: Image.Image) -> Image.Image:
    """1/_GRID scale mask that keeps a cell when at least a quarter of it is set."""
    size = (max(1, mask.width // _GRID), max(1, mask.height // _GRID))
    return mask.resize(size, Image.Resampling.BOX).point(_lut(64, 255))


def _long_thin(raw: Image.Image, max_width: float) -> Image.Image:
    """Keep the parts of ``raw`` that belong to a long line no wider than ``max_width``."""
    small = _shrink(raw)
    # Opening by the largest allowed line width isolates blobs (roofs, shields), which
    # are then removed so a line touching a roof still survives.
    size = max(3, 2 * round(max_width * raw.width / _GRID / 2) + 1)
    blobs = small.filter(ImageFilter.MinFilter(size)).filter(ImageFilter.MaxFilter(size + 2))
    lines = ImageChops.subtract(small, blobs)
    reach = 0.12 * max(small.size)
    canvas = bytearray(small.width * small.height)
    for (a, b, c, d), area, pixels in _components(lines):
        long_side = max(c - a, d - b)
        if long_side < reach or area > 0.45 * long_side * long_side:
            continue
        for index in pixels:
            canvas[index] = 255
    keep = Image.frombytes("L", small.size, bytes(canvas))
    return ImageChops.multiply(keep.resize(raw.size, Image.Resampling.NEAREST), raw)


def _track(hsv: tuple[Image.Image, ...], viewport: Box) -> Image.Image:
    """Mask of the rendered flight track.

    FR24 colours the line by altitude: white on the ground, yellow and lime when low,
    then green, blue and purple. Map roads are drawn beige-white, below the white test.
    """
    coloured = ImageChops.lighter(
        _hsv_mask(hsv, (40, 80), 0.48, 0.80), _hsv_mask(hsv, (80, 300), 0.62, 0.80)
    ).crop(viewport)
    white = ImageChops.multiply(hsv[1].point(_lut(0, 10)), hsv[2].point(_lut(250, 255))).crop(viewport)
    lines = ImageChops.lighter(_long_thin(coloured, 0.055), _long_thin(white, 0.055))
    full = Image.new("L", hsv[0].size)
    full.paste(lines, viewport[:2])
    return full


def _icon_on_track(hsv: tuple[Image.Image, ...], track: Image.Image, viewport: Box) -> Box | None:
    """The selected aircraft: one elongated red-orange shape sitting on the track line."""
    x0, y0, x1, y1 = viewport
    scale = (x1 - x0) / 1170
    red = _hsv_mask(hsv, (3, 29), 0.58, 0.45).crop(viewport)
    half = (red.width // 2, red.height // 2)
    red_small = red.resize(half, Image.Resampling.BOX).point(_lut(64, 255)).filter(ImageFilter.MaxFilter(3))
    data = track.crop(viewport).resize(half, Image.Resampling.BOX).point(_lut(100, 255)).tobytes()
    width, height = half
    hits: list[Box] = []
    for (a, b, c, d), area, pixels in _components(red_small):
        long_side, short_side = max(c - a, d - b), min(c - a, d - b)
        if not (14 * scale <= long_side <= 60 * scale and short_side >= 5 * scale and area >= 60 * scale * scale):
            continue
        if estimate_rotation([(i % width, i // width) for i in pixels])[2] < 1.6:
            continue  # round map pins share the colour
        pad = max(4, round(8 * scale))
        ring = [
            (a - pad, b - pad, a, d + pad),
            (c, b - pad, c + pad, d + pad),
            (a, b - pad, c, b),
            (a, d, c, d + pad),
        ]
        sides = sum(
            any(
                data[y * width + x]
                for y in range(max(0, top), min(height, bottom))
                for x in range(max(0, left), min(width, right))
            )
            for left, top, right, bottom in ring
        )
        if sides >= 2:  # the line continues on at least two sides
            hits.append((x0 + 2 * a, y0 + 2 * b, x0 + 2 * c, y0 + 2 * d))
    return hits[0] if len(hits) == 1 else None  # ambiguous means not confirmed


def read_screen_state(image: Image.Image) -> ScreenState:
    """Measure the map area and overlays of one screenshot or plain image tile."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    width, height = image.size
    phone = height / width >= _PHONE_ASPECT
    top = _panel_top(image) if phone else None
    if top is not None:
        profile, viewport = "FR24_PANEL", (0, round(height * _STATUS_BAR), width, top)
        occlusions = tuple(
            (round(a * width), round(b * height), round(c * width), round(d * height)) for a, b, c, d in _CHROME
        )
    elif phone:
        profile, viewport, occlusions = "PHONE_NO_PANEL", (0, round(height * _STATUS_BAR), width, height), ()
    else:
        profile, viewport, occlusions = "PLAIN_IMAGE", (0, 0, width, height), ()

    hsv = image.convert("HSV").split()
    if occlusions:  # the logo is track-coloured
        clean = image.copy()
        for box in occlusions:
            clean.paste((0, 0, 0), box)
        hsv = clean.convert("HSV").split()
    if profile == "PLAIN_IMAGE":  # no FR24 overlay to look for
        track, icon = Image.new("L", image.size), None
    else:
        track = _track(hsv, viewport)
        # The colour-only detector in rlsm_aircraft_markers is not used as a fallback: a
        # false icon would attach readings to the wrong place, while a missed one only
        # leaves them unattached.
        icon = _icon_on_track(hsv, track, viewport)
    return ScreenState(
        width=width,
        height=height,
        profile=profile,
        viewport=viewport,
        occlusions=occlusions,
        icon=icon,
        icon_method="ICON_ON_TRACK" if icon else None,
        has_track=track.getbbox() is not None,
        track_mask=track,
    )


def parse_panel_text(text: str) -> dict[str, Any]:
    """Panel text (from any OCR engine) to the fields this module binds."""
    joined = re.sub(r"(,\s+20\d{2})\s*\|?\s*(\d{1,2}:\d{2})", r"\1 | \2", " ".join((text or "").split()))
    row = parse_record({"ocr_text": joined, "ocr_char_count": len(joined)})
    fields = {
        key: row[key]
        for key in (
            "registration",
            "barometric_altitude_ft",
            "ground_speed_mph",
            "playback_date",
            "playback_time",
            "playback_timezone",
        )
    }
    return {key: value or None for key, value in fields.items()}


def bind_panel(state: ScreenState, panel_text: str | None) -> dict[str, Any]:
    """Attach the panel's readings to the visible ground only when the icon is there."""
    reading = parse_panel_text(panel_text) if panel_text else {}
    if not any(reading.values()):
        return {"status": NO_PANEL_READING, "applies_to_visible_ground": False, "reading": None, "reason": None}
    if state.icon is not None:
        return {
            "status": PANEL_AT_VIEWPORT,
            "applies_to_visible_ground": True,
            "reading": reading,
            "reason": "The aircraft icon is inside the visible map area.",
        }
    return {
        "status": PANEL_NOT_AT_VIEWPORT,
        "applies_to_visible_ground": False,
        "reading": reading,
        "reason": (
            "The aircraft icon is not confirmed in the visible map area. Altitude, speed and "
            "clock describe the aircraft at the playhead, not the ground shown here."
        ),
    }
