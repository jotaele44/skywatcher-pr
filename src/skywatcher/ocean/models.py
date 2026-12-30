"""Vessel position records (schemas/vessel_position.schema.json)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime, timezone
from hashlib import sha1
from typing import Any


class InvalidPosition(ValueError):
    """The source row has no usable identity, time or position."""


def normalize_mmsi(value: Any) -> str:
    """Nine-digit MMSI text. Sources send integers, which lose leading zeros."""

    text = "" if value is None or isinstance(value, bool) else str(value).strip()
    if not (text.isascii() and text.isdigit()) or len(text) > 9 or int(text) == 0:
        raise InvalidPosition(f"invalid MMSI: {value!r}")
    return text.zfill(9)


def normalize_time(value: Any) -> str:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise InvalidPosition(f"invalid time: {value!r}") from exc
    if parsed.tzinfo is None:
        raise InvalidPosition(f"time has no zone: {value!r}")
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def number(value: Any, minimum: float, below: float) -> float | None:
    """The value when it is a finite number in [minimum, below), else None."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) and minimum <= value < below else None


def _integer(value: Any, minimum: int, below: int) -> int | None:
    found = number(value, minimum, below)
    return int(found) if found is not None and found == int(found) else None


def _text(value: Any) -> str | None:
    # AIS pads text fields with "@" and spaces.
    text = value.rstrip("@ ").strip() if isinstance(value, str) else ""
    return text or None


def vessel_record(row: Mapping[str, Any], *, source: str, source_tier: str, mode: str) -> dict[str, Any]:
    """Build one record from already-renamed source fields.

    AIS "not available" codes (course 360, heading 511, speed 102.3, status 15,
    ship type 0) become None, so no consumer can mistake one for a measurement.
    """

    mmsi = normalize_mmsi(row.get("mmsi"))
    observed_at = normalize_time(row.get("observed_at"))
    lat, lon = row.get("lat"), row.get("lon")
    # AIS uses latitude 91 and longitude 181 for "no position".
    if number(lat, -90, 90.000001) is None or number(lon, -180, 180.000001) is None:
        raise InvalidPosition("no usable position")
    fingerprint = "|".join((source, mmsi, observed_at, repr(lat), repr(lon)))
    return {
        "record_id": "vessel_" + sha1(fingerprint.encode("utf-8")).hexdigest()[:16],
        "source": source,
        "source_tier": source_tier,
        "source_feed": _text(row.get("source_feed")),
        "mode": mode,
        "observed_at": observed_at,
        "mmsi": mmsi,
        "lat": lat,
        "lon": lon,
        "sog_kn": number(row.get("sog_kn"), 0, 102.3),
        "cog_deg": number(row.get("cog_deg"), 0, 360),
        "heading_deg": number(row.get("heading_deg"), 0, 360),
        "nav_status": _integer(row.get("nav_status"), 0, 15),
        "vessel_name": _text(row.get("vessel_name")),
        "call_sign": _text(row.get("call_sign")),
        "imo": _integer(row.get("imo"), 1, 10_000_000),
        "ship_type": _integer(row.get("ship_type"), 1, 256),
        "flag": _text(row.get("flag")),
        "destination": _text(row.get("destination")),
        "length_m": number(row.get("length_m"), 0.1, 1023),
        "beam_m": number(row.get("beam_m"), 0.1, 127),
        "draught_m": number(row.get("draught_m"), 0.1, 25.6),
        "operational_use_allowed": False,
    }
