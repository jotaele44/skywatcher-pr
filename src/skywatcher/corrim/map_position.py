"""Position a north-up screenshot from two points a person recognised on it.

Coordinates arrive with one request and are used for that request only. The report says
how the image was positioned, never where it is.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# Puerto Rico with Mona, Vieques and Culebra.
_LAT, _LON = (17.6, 18.7), (-68.1, -65.1)
_M_PER_DEG = 111_320.0
_MIN_SPREAD = 0.15  # of the map width, so one misplaced click cannot swing the scale
_MAX_TILT_DEG = 5.0  # more than this and the points disagree, or the map is rotated


class MapPositionError(ValueError):
    """The two points cannot position this image. The message is safe to show."""


@dataclass(frozen=True)
class MapPosition:
    locate: Callable[[float, float], tuple[float, float]]  # source px -> (lat, lon)
    metres_per_px: float
    point_error_m: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "SET_FROM_TWO_POINTS",
            "metres_per_px": round(self.metres_per_px, 3),
            "point_error_m": round(self.point_error_m, 1),
        }


def _points(text: str) -> list[tuple[float, float, float, float]]:
    try:
        rows = json.loads(text)
        points = [tuple(float(row[key]) for key in ("x", "y", "lat", "lon")) for row in rows]
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise MapPositionError("Send two points, each with x, y, lat and lon.") from exc
    if len(points) != 2 or not all(math.isfinite(value) for point in points for value in point):
        raise MapPositionError("Send two points, each with x, y, lat and lon.")
    return points  # type: ignore[return-value]


def position_from_points(text: str, viewport: tuple[int, int, int, int]) -> MapPosition:
    """Fit one scale to two control points, assuming the map is drawn north-up."""
    (xa, ya, lat_a, lon_a), (xb, yb, lat_b, lon_b) = points = _points(text)
    left, top, right, bottom = viewport
    for x, y, lat, lon in points:
        if not (left <= x <= right and top <= y <= bottom):
            raise MapPositionError("Both points must be on the visible map.")
        if not (_LAT[0] <= lat <= _LAT[1] and _LON[0] <= lon <= _LON[1]):
            raise MapPositionError("Both coordinates must be in Puerto Rico, as latitude then longitude.")
    # Pixel and ground offsets from the first point to the second, as east + north*i.
    pixels = complex(xb - xa, ya - yb)
    if abs(pixels) < _MIN_SPREAD * (right - left):
        raise MapPositionError("The points are too close together. Pick two further apart.")
    lat0, lon0 = (lat_a + lat_b) / 2, (lon_a + lon_b) / 2
    lon_m = _M_PER_DEG * math.cos(math.radians(lat0))
    ground = complex((lon_b - lon_a) * lon_m, (lat_b - lat_a) * _M_PER_DEG)
    ratio = ground / pixels
    if not ratio or abs(math.degrees(math.atan2(ratio.imag, ratio.real))) > _MAX_TILT_DEG:
        raise MapPositionError(
            "The two points do not fit a north-up map. Check for swapped points or a mistyped coordinate."
        )
    scale = ratio.real
    x0, y0 = (xa + xb) / 2, (ya + yb) / 2

    def locate(x: float, y: float) -> tuple[float, float]:
        return lat0 - (y - y0) * scale / _M_PER_DEG, lon0 + (x - x0) * scale / lon_m

    return MapPosition(locate, scale, abs(ground - scale * pixels) / 2)
