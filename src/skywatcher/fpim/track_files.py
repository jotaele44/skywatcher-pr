"""FPIM track-file parsing: CSV, KML, KMZ and GPX flight-track exports.

Turns the bytes of one uploaded track file into canonical track segments
(ordered WGS84 lat/lon points with their raw altitude, time, speed and
heading). It is the server-side counterpart of
``frontend/src/lib/flightIngestion.js`` and of the standalone
``tools/satim_engine/src/satim_engine/tracks.py`` CLI parsers, and keeps their
column aliases and status vocabulary so the three agree on the same input.

What it guarantees:

* Fail closed. A file that cannot be parsed, or that holds no segment with at
  least ``MIN_SEGMENT_POINTS`` valid points (the flight-corpus v4 trajectory
  gate), comes back with a non-READY status and no segments.
* No identity synthesis. Callsign, registration, ICAO24 and aircraft type are
  copied only from fields the source states. A field with more than one
  distinct value is kept as a conflict, never resolved to a winner. No mission
  or intent is inferred.
* Nothing implicit is promoted to fact. A timestamp without an explicit zone
  keeps only its raw text (``timestamp_utc`` stays None), and an altitude whose
  unit the source does not state is ``unknown``.
* Hostile input is bounded. XML is parsed with defusedxml with DTDs
  forbidden, so the parser itself refuses a DOCTYPE or ENTITY declaration in
  any encoding; KMZ archives are read in memory under entry-count, size and
  compression-ratio limits, with unsafe member paths refused.

Imports the stdlib and defusedxml only. Must not import satim/corrim.
"""

from __future__ import annotations

import csv
import io
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeET

PARSER_VERSION = "fpim-track-files/1"

MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_POINTS = 500_000
MIN_SEGMENT_POINTS = 2
HEADER_SCAN_ROWS = 500
KMZ_MAX_ENTRIES = 64
KMZ_MAX_UNCOMPRESSED_BYTES = MAX_SOURCE_BYTES
KMZ_MAX_COMPRESSION_RATIO = 100

WGS84 = "EPSG:4326"

FORMATS = {".csv": "csv", ".kml": "kml", ".kmz": "kmz", ".gpx": "gpx"}

# Status vocabulary shared with FLIGHT_INGEST_STATUS in
# frontend/src/lib/flightIngestion.js, plus two server-only states for archives
# and size limits.
READY = "READY"
EMPTY_TRACK = "EMPTY_TRACK"
SCHEMA_UNRESOLVED = "SCHEMA_UNRESOLVED"
COORDINATE_BINDING_UNRESOLVED = "COORDINATE_BINDING_UNRESOLVED"
MALFORMED_CSV = "MALFORMED_CSV"
MALFORMED_XML = "MALFORMED_XML"
MALFORMED_ARCHIVE = "MALFORMED_ARCHIVE"
UNSUPPORTED_GEOMETRY = "UNSUPPORTED_GEOMETRY"
LIMIT_EXCEEDED = "LIMIT_EXCEEDED"

STATUSES = frozenset(
    {
        READY,
        EMPTY_TRACK,
        SCHEMA_UNRESOLVED,
        COORDINATE_BINDING_UNRESOLVED,
        MALFORMED_CSV,
        MALFORMED_XML,
        MALFORMED_ARCHIVE,
        UNSUPPORTED_GEOMETRY,
        LIMIT_EXCEEDED,
    }
)

LAT_NAMES = ("lat", "latitude", "y", "gps_lat", "position_lat")
LON_NAMES = ("lon", "lng", "longitude", "x", "gps_lon", "position_lon")
TIME_NAMES = ("timestamp", "time", "datetime", "date", "utc", "seen", "created_at")
ALT_NAMES = ("alt", "altitude", "altitude_ft", "altitude_m", "baro_altitude", "geo_altitude")
SPD_NAMES = ("speed", "groundspeed", "gs", "speed_mph", "velocity", "ground_speed")
HDG_NAMES = ("heading", "track", "bearing", "course", "direction")
CALLSIGN_NAMES = ("callsign", "call_sign")
REGISTRATION_NAMES = ("registration", "reg", "tail", "tail_number", "aircraft_registration")
ICAO24_NAMES = ("icao24", "hex", "hex_code", "mode_s", "transponder")
AIRCRAFT_TYPE_NAMES = ("aircraft_type", "aircrafttype", "type_code", "typecode")
POSITION_NAMES = ("position", "coordinates", "coordinate", "lat_lon", "latlon")
START_LAT_NAMES = ("start_lat", "start_latitude")
START_LON_NAMES = ("start_lon", "start_lng", "start_longitude")
END_LAT_NAMES = ("end_lat", "end_latitude")
END_LON_NAMES = ("end_lon", "end_lng", "end_longitude")

# The FR24 playback CSV export header, documented verbatim in
# docs/FR24_PRODUCTION_PROMOTION_RUNBOOK.md. Only a file carrying all of these
# columns is read as an FR24 export, whose altitude is in feet.
FR24_EXPORT_COLUMNS = frozenset(
    {"timestamp", "utc", "callsign", "position", "altitude", "speed", "direction"}
)
_ALT_UNIT_BY_COLUMN = {
    "altitude_ft": "ft",
    "altitude_m": "m",
    "baro_altitude": "m",
    "geo_altitude": "m",
}

_DELIMITERS = (",", ";", "\t", "|")
_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin1")
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
_POSITION_RE = re.compile(rf"^\s*({_NUMBER})\s*,\s*({_NUMBER})\s*$")
_EPOCH_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_FRACTION_RE = re.compile(r"(\d{2}:\d{2}:\d{2})\.(\d+)")
_FR24_REG_RE = re.compile(r"flightradar24\.com/reg/([a-z0-9-]+)", re.IGNORECASE)
_AIRCRAFT_TYPE_RE = re.compile(r"Aircraft\s*\(([a-z0-9-]+)\)", re.IGNORECASE)
# Epoch seconds are accepted between 1973-03-03 (the first 9-digit value) and
# 2100-01-01. The floor keeps compact YYYYMMDD dates (8 digits) from being
# misread as seconds after 1970.
_EPOCH_MIN_SECONDS = 100_000_000
_EPOCH_MAX_SECONDS = 4_102_444_800


@dataclass(frozen=True)
class TrackPoint:
    """One observed position, as the source states it."""

    lat: float
    lon: float
    altitude_raw: float | None = None
    altitude_unit: str = "unknown"
    timestamp_raw: str | None = None
    timestamp_utc: str | None = None
    speed_raw: float | None = None
    heading_raw: float | None = None


@dataclass(frozen=True)
class TrackSegment:
    """An ordered run of points the source presents as one track."""

    index: int
    label: str | None
    identity_status: str
    identity_values: dict[str, tuple[str, ...]]
    points: tuple[TrackPoint, ...]

    def _single(self, field_name: str) -> str | None:
        values = self.identity_values.get(field_name, ())
        return values[0] if len(values) == 1 else None

    @property
    def callsign(self) -> str | None:
        return self._single("callsign")

    @property
    def registration(self) -> str | None:
        return self._single("registration")

    @property
    def icao24(self) -> str | None:
        return self._single("icao24")

    @property
    def aircraft_type(self) -> str | None:
        return self._single("aircraft_type")

    @property
    def time_basis(self) -> str:
        """``timestamped`` when every point has a UTC time, ``partial`` or ``none``."""
        timed = sum(1 for point in self.points if point.timestamp_utc)
        if timed == 0:
            return "none"
        return "timestamped" if timed == len(self.points) else "partial"

    @property
    def first_time_utc(self) -> str | None:
        times = [p.timestamp_utc for p in self.points if p.timestamp_utc]
        return min(times) if times else None

    @property
    def last_time_utc(self) -> str | None:
        times = [p.timestamp_utc for p in self.points if p.timestamp_utc]
        return max(times) if times else None

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        """(min_lon, min_lat, max_lon, max_lat)."""
        lons = [p.lon for p in self.points]
        lats = [p.lat for p in self.points]
        return (min(lons), min(lats), max(lons), max(lats))


@dataclass(frozen=True)
class ParsedTrackFile:
    """The parse of one track file. Only a READY file carries segments."""

    status: str
    format: str | None
    manifestation: str | None = None
    crs: str | None = None
    crs_basis: str | None = None
    segments: tuple[TrackSegment, ...] = ()
    diagnostics: dict[str, Any] = field(default_factory=dict)
    parser_version: str = PARSER_VERSION

    @property
    def ready(self) -> bool:
        return self.status == READY

    @property
    def point_count(self) -> int:
        return sum(len(segment.points) for segment in self.segments)


class _LimitExceeded(Exception):
    pass


def track_file_format(filename: str) -> str | None:
    """The format a filename's extension names, or None when unsupported."""
    return FORMATS.get(PurePosixPath(str(filename).replace("\\", "/")).suffix.lower())


def parse_track_file(data: bytes, filename: str) -> ParsedTrackFile:
    """Parse one track file's bytes. Never raises for bad input."""
    fmt = track_file_format(filename)
    if fmt is None:
        return ParsedTrackFile(
            status=UNSUPPORTED_GEOMETRY,
            format=None,
            diagnostics={"reason": "unsupported_extension", "filename": str(filename)},
        )
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("data must be bytes")
    if len(data) > MAX_SOURCE_BYTES:
        return ParsedTrackFile(
            status=LIMIT_EXCEEDED,
            format=fmt,
            diagnostics={"reason": "source_too_large", "max_bytes": MAX_SOURCE_BYTES},
        )
    try:
        if fmt == "csv":
            return _parse_csv(bytes(data))
        if fmt == "kml":
            return _parse_kml(bytes(data), fmt="kml")
        if fmt == "kmz":
            return _parse_kmz(bytes(data))
        return _parse_gpx(bytes(data))
    except _LimitExceeded:
        return ParsedTrackFile(
            status=LIMIT_EXCEEDED,
            format=fmt,
            diagnostics={"reason": "too_many_points", "max_points": MAX_POINTS},
        )


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------


def _normalize_name(value: object) -> str:
    return str(value or "").strip().strip('"').strip("'").strip().lower().replace(" ", "_")


def _clean_text(value: object) -> str | None:
    text = str(value if value is not None else "").strip()
    return text or None


def _to_number(value: object) -> float | None:
    text = _clean_text(value)
    if text is None:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _lat_lon(lat: float | None, lon: float | None) -> tuple[float, float] | None:
    """The pair when both are present and within WGS84 bounds, else None."""
    if lat is None or lon is None:
        return None
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return (lat, lon)
    return None


def normalize_timestamp(raw: object) -> str | None:
    """An explicit-zone or epoch timestamp as ``YYYY-MM-DDTHH:MM:SS.mmmZ``.

    Returns None for anything else, including ISO text without a zone: a
    zone the source does not state is not assumed to be UTC.
    """
    text = _clean_text(raw)
    if text is None:
        return None
    moment: datetime | None = None
    if _EPOCH_RE.match(text):
        value = float(text)
        if abs(value) >= 1e11:  # milliseconds
            value /= 1000.0
        if _EPOCH_MIN_SECONDS <= value < _EPOCH_MAX_SECONDS:
            moment = datetime.fromtimestamp(value, tz=timezone.utc)
    else:
        candidate = text.replace(" ", "T", 1) if "T" not in text else text
        if candidate.endswith(("Z", "z")):
            candidate = candidate[:-1] + "+00:00"
        candidate = _FRACTION_RE.sub(lambda m: f"{m.group(1)}.{(m.group(2) + '000000')[:6]}", candidate)
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            parsed = None
        if parsed is not None and parsed.tzinfo is not None:
            moment = parsed.astimezone(timezone.utc)
    if moment is None:
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def _identity(values: dict[str, set[str]]) -> tuple[str, dict[str, tuple[str, ...]]]:
    """Identity status and the sorted distinct values, per field."""
    ordered = {name: tuple(sorted(found)) for name, found in values.items() if found}
    if any(len(found) > 1 for found in ordered.values()):
        return "UNRESOLVED_CONFLICT", ordered
    return ("SOURCE_IDENTITY_PRESENT" if ordered else "UNRESOLVED"), ordered


def _empty_identity() -> dict[str, set[str]]:
    return {"callsign": set(), "registration": set(), "icao24": set(), "aircraft_type": set()}


class _PointBudget:
    def __init__(self) -> None:
        self.count = 0

    def take(self, n: int = 1) -> None:
        self.count += n
        if self.count > MAX_POINTS:
            raise _LimitExceeded


def _finish(
    *,
    fmt: str,
    manifestation: str,
    crs_basis: str,
    candidates: list[tuple[str | None, dict[str, set[str]], list[TrackPoint]]],
    diagnostics: dict[str, Any],
    empty_status: str = EMPTY_TRACK,
) -> ParsedTrackFile:
    """Apply the 2-point trajectory gate and build the result."""
    segments: list[TrackSegment] = []
    rejected: list[dict[str, Any]] = []
    for label, identity_values, points in candidates:
        if len(points) < MIN_SEGMENT_POINTS:
            rejected.append({"label": label, "points": len(points), "reason": "fewer_than_2_points"})
            continue
        status, values = _identity(identity_values)
        segments.append(
            TrackSegment(
                index=len(segments),
                label=label,
                identity_status=status,
                identity_values=values,
                points=tuple(points),
            )
        )
    diagnostics = dict(diagnostics)
    diagnostics["rejected_segments"] = rejected
    diagnostics["accepted_segments"] = len(segments)
    diagnostics["accepted_points"] = sum(len(s.points) for s in segments)
    if not segments:
        return ParsedTrackFile(
            status=empty_status,
            format=fmt,
            manifestation=manifestation,
            crs=WGS84,
            crs_basis=crs_basis,
            diagnostics=diagnostics,
        )
    return ParsedTrackFile(
        status=READY,
        format=fmt,
        manifestation=manifestation,
        crs=WGS84,
        crs_basis=crs_basis,
        segments=tuple(segments),
        diagnostics=diagnostics,
    )


# --------------------------------------------------------------------------
# CSV
# --------------------------------------------------------------------------


def _find_column(headers: list[str], aliases: tuple[str, ...]) -> int | None:
    by_norm: dict[str, int] = {}
    for index, header in enumerate(headers):
        by_norm.setdefault(_normalize_name(header), index)
    for alias in aliases:
        if alias in by_norm:
            return by_norm[alias]
    return None


def _coordinate_header(names: set[str]) -> bool:
    has_split = bool(names.intersection(LAT_NAMES)) and bool(names.intersection(LON_NAMES))
    has_position = bool(names.intersection(POSITION_NAMES))
    has_segments = all(
        names.intersection(group)
        for group in (START_LAT_NAMES, START_LON_NAMES, END_LAT_NAMES, END_LON_NAMES)
    )
    return has_split or has_position or has_segments


def _split_line(line: str, delimiter: str) -> list[str] | None:
    try:
        return next(csv.reader([line], delimiter=delimiter, strict=True))
    except (csv.Error, StopIteration):
        return None


def _detect_delimiter(line: str) -> str:
    best, best_count = ",", 1
    for delimiter in _DELIMITERS:
        cells = _split_line(line, delimiter)
        if cells is not None and len(cells) > best_count:
            best, best_count = delimiter, len(cells)
    return best


def _decode(data: bytes) -> tuple[str, str]:
    for encoding in _ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode("latin1"), "latin1"  # latin1 never fails; kept for type completeness


def _parse_csv(data: bytes) -> ParsedTrackFile:
    text, encoding = _decode(data)
    lines = text.splitlines()
    scanned = min(len(lines), HEADER_SCAN_ROWS)
    header_index = -1
    delimiter = ","
    for index in range(scanned):
        line = lines[index]
        if not line.strip():
            continue
        candidate = _detect_delimiter(line)
        cells = _split_line(line, candidate)
        if cells is None:
            continue
        if _coordinate_header({_normalize_name(cell) for cell in cells}):
            header_index, delimiter = index, candidate
            break
    base_diag: dict[str, Any] = {"encoding": encoding, "scanned_rows": scanned}
    if header_index < 0:
        return ParsedTrackFile(status=SCHEMA_UNRESOLVED, format="csv", diagnostics=base_diag)

    try:
        rows = list(
            csv.reader(io.StringIO("\n".join(lines[header_index:])), delimiter=delimiter, strict=True)
        )
    except csv.Error as exc:
        return ParsedTrackFile(
            status=MALFORMED_CSV,
            format="csv",
            diagnostics={**base_diag, "error": str(exc), "header_index": header_index},
        )
    headers = rows[0]
    body = [row for row in rows[1:] if any(cell.strip() for cell in row)]
    diag: dict[str, Any] = {
        **base_diag,
        "header_index": header_index,
        "delimiter": delimiter,
        "headers": headers,
        "data_rows": len(body),
        "ragged_rows": sum(1 for row in body if len(row) != len(headers)),
    }
    if not body:
        return ParsedTrackFile(status=EMPTY_TRACK, format="csv", diagnostics=diag)

    def cell(row: list[str], column: int | None) -> str | None:
        if column is None or column >= len(row):
            return None
        return row[column]

    names = {_normalize_name(h) for h in headers}
    time_col = _find_column(headers, TIME_NAMES)
    alt_col = _find_column(headers, ALT_NAMES)
    spd_col = _find_column(headers, SPD_NAMES)
    hdg_col = _find_column(headers, HDG_NAMES)
    identity_cols = {
        "callsign": _find_column(headers, CALLSIGN_NAMES),
        "registration": _find_column(headers, REGISTRATION_NAMES),
        "icao24": _find_column(headers, ICAO24_NAMES),
        "aircraft_type": _find_column(headers, AIRCRAFT_TYPE_NAMES),
    }
    altitude_unit = "unknown"
    if alt_col is not None:
        altitude_unit = _ALT_UNIT_BY_COLUMN.get(_normalize_name(headers[alt_col]), "unknown")
        if altitude_unit == "unknown" and names >= FR24_EXPORT_COLUMNS:
            altitude_unit = "ft"
    diag["altitude_unit"] = altitude_unit

    budget = _PointBudget()
    invalid = 0

    def make_point(row: list[str], position: tuple[float, float]) -> TrackPoint:
        raw_time = _clean_text(cell(row, time_col))
        altitude = _to_number(cell(row, alt_col))
        return TrackPoint(
            lat=position[0],
            lon=position[1],
            altitude_raw=altitude,
            altitude_unit=altitude_unit if altitude is not None else "unknown",
            timestamp_raw=raw_time,
            timestamp_utc=normalize_timestamp(raw_time),
            speed_raw=_to_number(cell(row, spd_col)),
            heading_raw=_to_number(cell(row, hdg_col)),
        )

    def note_identity(row: list[str], identity: dict[str, set[str]]) -> None:
        for name, column in identity_cols.items():
            value = _clean_text(cell(row, column))
            if value:
                identity[name].add(value)

    start_cols = (_find_column(headers, START_LAT_NAMES), _find_column(headers, START_LON_NAMES))
    end_cols = (_find_column(headers, END_LAT_NAMES), _find_column(headers, END_LON_NAMES))
    if None not in start_cols and None not in end_cols:
        # Derived segment table: each row is one start->end segment. Rows that
        # share an endpoint chain into one track; a gap starts a new one, so no
        # line is ever drawn between segments the table does not connect.
        candidates: list[tuple[str | None, dict[str, set[str]], list[TrackPoint]]] = []
        current: list[TrackPoint] = []
        identity = _empty_identity()
        for row in body:
            start = _lat_lon(_to_number(cell(row, start_cols[0])), _to_number(cell(row, start_cols[1])))
            end = _lat_lon(_to_number(cell(row, end_cols[0])), _to_number(cell(row, end_cols[1])))
            if start is None or end is None:
                invalid += 1
                continue
            start_point = make_point(row, start)
            end_point = make_point(row, end)
            if current and (current[-1].lat, current[-1].lon) == (start_point.lat, start_point.lon):
                budget.take()
                current.append(end_point)
            else:
                if current:
                    candidates.append((None, identity, current))
                    identity = _empty_identity()
                budget.take(2)
                current = [start_point, end_point]
            note_identity(row, identity)
        if current:
            candidates.append((None, identity, current))
        diag["invalid_rows"] = invalid
        return _finish(
            fmt="csv",
            manifestation="DERIVED_SEGMENT_TABLE",
            crs_basis="assumed_decimal_degrees",
            candidates=candidates,
            diagnostics=diag,
            empty_status=COORDINATE_BINDING_UNRESOLVED if not candidates else EMPTY_TRACK,
        )

    lat_col = _find_column(headers, LAT_NAMES)
    lon_col = _find_column(headers, LON_NAMES)
    position_col = _find_column(headers, POSITION_NAMES)
    if (lat_col is None or lon_col is None) and position_col is None:
        return ParsedTrackFile(status=COORDINATE_BINDING_UNRESOLVED, format="csv", diagnostics=diag)

    split = lat_col is not None and lon_col is not None
    points: list[TrackPoint] = []
    identity = _empty_identity()
    for row in body:
        if split:
            position = _lat_lon(_to_number(cell(row, lat_col)), _to_number(cell(row, lon_col)))
        else:
            match = _POSITION_RE.match(cell(row, position_col) or "")
            position = _lat_lon(float(match.group(1)), float(match.group(2))) if match else None
        if position is None:
            invalid += 1
            continue
        budget.take()
        points.append(make_point(row, position))
        note_identity(row, identity)
    diag["invalid_rows"] = invalid
    return _finish(
        fmt="csv",
        manifestation="SPLIT_COORDINATES" if split else "FR24_POSITION",
        crs_basis="assumed_decimal_degrees",
        candidates=[(None, identity, points)] if points else [],
        diagnostics=diag,
        empty_status=COORDINATE_BINDING_UNRESOLVED if not points else EMPTY_TRACK,
    )


# --------------------------------------------------------------------------
# XML (KML, GPX)
# --------------------------------------------------------------------------


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1].lower()


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if _local(child.tag) == name]


def _descendants(element: ET.Element, name: str) -> list[ET.Element]:
    return [node for node in element.iter() if _local(node.tag) == name]


def _load_xml(data: bytes, fmt: str) -> tuple[ET.Element | None, ParsedTrackFile | None]:
    # The parser refuses any DTD, whatever the document's encoding, which covers
    # entity expansion ("billion laughs") and external entities. expat reads
    # only UTF-8, UTF-16 and single-byte encodings, so a file that declares a
    # multi-byte legacy one (Shift_JIS, Big5, GB2312...) is reported, not raised.
    diagnostics: dict[str, Any]
    try:
        return SafeET.fromstring(data, forbid_dtd=True), None
    except DefusedXmlException:  # before ValueError: it is a subclass
        diagnostics = {"reason": "dtd_or_entity_declaration_refused"}
    except ET.ParseError as exc:
        diagnostics = {"reason": "parse_error", "error": str(exc)}
    except ValueError as exc:  # pyexpat: "multi-byte encodings are not supported"
        diagnostics = {"reason": "unsupported_encoding", "error": str(exc)}
    return None, ParsedTrackFile(status=MALFORMED_XML, format=fmt, diagnostics=diagnostics)


def _kml_document_identity(root: ET.Element) -> tuple[str | None, dict[str, set[str]]]:
    """The document name and the callsign FR24 writes after its "/".

    Read as frontend/src/lib/flightIngestion.js reads them. Registration and
    aircraft type are scoped per placemark by :func:`_add_description_identity`.
    """
    names = _descendants(root, "name")
    document_name = _clean_text(names[0].text) if names else None
    identity = _empty_identity()
    if document_name and "/" in document_name:
        candidate = _clean_text(document_name.rsplit("/", 1)[-1])
        if candidate and candidate != "-":
            identity["callsign"].add(candidate)
    return document_name, identity


def _add_description_identity(descriptions: list[ET.Element], identity: dict[str, set[str]]) -> None:
    """Every FR24 registration link and ``Aircraft (TYPE)`` the descriptions state.

    All values are kept, so two aircraft in one scope become a conflict rather
    than the first one winning.
    """
    for node in descriptions:
        text = str(node.text or "")
        identity["registration"].update(match.upper() for match in _FR24_REG_RE.findall(text))
        identity["aircraft_type"].update(match.upper() for match in _AIRCRAFT_TYPE_RE.findall(text))


def _merge_identity(into: dict[str, set[str]], other: dict[str, set[str]]) -> None:
    for name, values in other.items():
        into[name] |= values


def _kml_coordinate_tokens(text: str | None) -> list[str]:
    cleaned = re.sub(r"\s*,\s*", ",", str(text or "").strip())
    return [token for token in cleaned.split() if token]


def _kml_point(lon_raw: str, lat_raw: str, alt_raw: str | None, when: str | None) -> TrackPoint | None:
    position = _lat_lon(_to_number(lat_raw), _to_number(lon_raw))
    if position is None:
        return None
    altitude = _to_number(alt_raw)
    raw_time = _clean_text(when)
    return TrackPoint(
        lat=position[0],
        lon=position[1],
        altitude_raw=altitude,
        altitude_unit="m" if altitude is not None else "unknown",
        timestamp_raw=raw_time,
        timestamp_utc=normalize_timestamp(raw_time),
    )


def _parse_kml(data: bytes, *, fmt: str, archive_diag: dict[str, Any] | None = None) -> ParsedTrackFile:
    root, failure = _load_xml(data, fmt)
    if failure is not None:
        return failure
    assert root is not None
    document_name, document_identity = _kml_document_identity(root)
    parents = {child: parent for parent in root.iter() for child in parent}
    budget = _PointBudget()
    invalid = 0

    def copy_identity(source: dict[str, set[str]] = document_identity) -> dict[str, set[str]]:
        return {name: set(values) for name, values in source.items()}

    def placemark_identity(placemark: ET.Element) -> dict[str, set[str]]:
        """The document callsign, plus what the placemark and its containers' own descriptions state.

        A description in one placemark never names the aircraft of another.
        """
        identity = copy_identity()
        _add_description_identity(_descendants(placemark, "description"), identity)
        container = parents.get(placemark)
        while container is not None:
            _add_description_identity(_children(container, "description"), identity)
            container = parents.get(container)
        return identity

    gx_tracks: list[tuple[str | None, dict[str, set[str]], list[TrackPoint]]] = []
    linestrings: list[tuple[str | None, dict[str, set[str]], list[TrackPoint]]] = []
    timed_points: list[TrackPoint] = []
    untimed_points: list[TrackPoint] = []
    # Point tracks join many placemarks, so they carry what all of them state.
    timed_identity = copy_identity()
    untimed_identity = copy_identity()
    count_mismatches = 0

    placemarks = _descendants(root, "placemark")
    for placemark in placemarks:
        label = _clean_text(next((c.text for c in _children(placemark, "name")), None))
        scoped = placemark_identity(placemark)
        for track in _descendants(placemark, "track"):
            whens = [node.text for node in _children(track, "when")]
            coords = [node.text for node in _children(track, "coord")]
            if len(whens) != len(coords):
                count_mismatches += 1
            points: list[TrackPoint] = []
            for index, coord in enumerate(coords):
                parts = str(coord or "").split()
                point = (
                    _kml_point(parts[0], parts[1], parts[2] if len(parts) > 2 else None,
                               whens[index] if index < len(whens) else None)
                    if len(parts) >= 2 else None
                )
                if point is None:
                    invalid += 1
                    continue
                budget.take()
                points.append(point)
            gx_tracks.append((label, copy_identity(scoped), points))
        for line in _descendants(placemark, "linestring"):
            points = []
            for coordinates in _children(line, "coordinates"):
                for token in _kml_coordinate_tokens(coordinates.text):
                    parts = token.split(",")
                    point = _kml_point(parts[0], parts[1], parts[2] if len(parts) > 2 else None, None) \
                        if len(parts) >= 2 else None
                    if point is None:
                        invalid += 1
                        continue
                    budget.take()
                    points.append(point)
            linestrings.append((label, copy_identity(scoped), points))
        when_nodes = [w for stamp in _children(placemark, "timestamp") for w in _children(stamp, "when")]
        when = when_nodes[0].text if when_nodes else None
        for point_node in _descendants(placemark, "point"):
            for coordinates in _children(point_node, "coordinates"):
                tokens = _kml_coordinate_tokens(coordinates.text)
                if not tokens:
                    continue
                parts = tokens[0].split(",")
                point = _kml_point(parts[0], parts[1], parts[2] if len(parts) > 2 else None, when) \
                    if len(parts) >= 2 else None
                if point is None:
                    invalid += 1
                    continue
                budget.take()
                (timed_points if point.timestamp_utc else untimed_points).append(point)
                _merge_identity(timed_identity if point.timestamp_utc else untimed_identity, scoped)

    diag: dict[str, Any] = {
        **(archive_diag or {}),
        "document_name": document_name,
        "placemarks": len(placemarks),
        "gx_tracks": len(gx_tracks),
        "linestrings": len(linestrings),
        "timestamped_points": len(timed_points),
        "untimed_points": len(untimed_points),
        "invalid_coordinates": invalid,
        "gx_track_when_coord_mismatches": count_mismatches,
    }
    # One extraction mode per document, in this order, so a file that draws
    # the same flight both as timestamped trail points and as a route line is
    # not counted twice. What the chosen mode leaves out is reported above.
    if any(points for _, _, points in gx_tracks):
        mode, candidates = "KML_GX_TRACK", gx_tracks
    elif len(timed_points) >= MIN_SEGMENT_POINTS:
        mode, candidates = "KML_TIMESTAMPED_POINTS", [(document_name, timed_identity, timed_points)]
    elif any(points for _, _, points in linestrings):
        mode, candidates = "KML_LINESTRING", linestrings
    elif untimed_points:
        mode, candidates = "KML_POINTS", [(document_name, untimed_identity, untimed_points)]
    else:
        mode, candidates = "KML_METADATA_ONLY", []
    diag["extraction_mode"] = mode
    return _finish(fmt=fmt, manifestation=mode, crs_basis="format_spec", candidates=candidates, diagnostics=diag)


def _parse_gpx(data: bytes) -> ParsedTrackFile:
    root, failure = _load_xml(data, "gpx")
    if failure is not None:
        return failure
    assert root is not None
    budget = _PointBudget()
    invalid = 0

    def read_points(nodes: list[ET.Element]) -> list[TrackPoint]:
        nonlocal invalid
        points: list[TrackPoint] = []
        for node in nodes:
            position = _lat_lon(_to_number(node.attrib.get("lat")), _to_number(node.attrib.get("lon")))
            if position is None:
                invalid += 1
                continue
            elevation = _to_number(next((c.text for c in _children(node, "ele")), None))
            raw_time = _clean_text(next((c.text for c in _children(node, "time")), None))
            budget.take()
            points.append(
                TrackPoint(
                    lat=position[0],
                    lon=position[1],
                    altitude_raw=elevation,
                    altitude_unit="m" if elevation is not None else "unknown",
                    timestamp_raw=raw_time,
                    timestamp_utc=normalize_timestamp(raw_time),
                )
            )
        return points

    def name_of(node: ET.Element) -> str | None:
        return _clean_text(next((c.text for c in _children(node, "name")), None))

    tracks = [
        (name_of(trk), _empty_identity(), read_points(_children(segment, "trkpt")))
        for trk in _descendants(root, "trk")
        for segment in _children(trk, "trkseg")
    ]
    routes = [(name_of(rte), _empty_identity(), read_points(_children(rte, "rtept"))) for rte in _descendants(root, "rte")]
    waypoints = read_points(_children(root, "wpt"))
    diag: dict[str, Any] = {
        "track_segments": len(tracks),
        "routes": len(routes),
        "waypoints": len(waypoints),
        "invalid_coordinates": invalid,
    }
    if any(points for _, _, points in tracks):
        mode, candidates = "GPX_TRACK", tracks
    elif any(points for _, _, points in routes):
        mode, candidates = "GPX_ROUTE", routes
    elif waypoints:
        mode, candidates = "GPX_WAYPOINTS", [(None, _empty_identity(), waypoints)]
    else:
        mode, candidates = "GPX_EMPTY", []
    diag["extraction_mode"] = mode
    return _finish(fmt="gpx", manifestation=mode, crs_basis="format_spec", candidates=candidates, diagnostics=diag)


# --------------------------------------------------------------------------
# KMZ
# --------------------------------------------------------------------------


def _unsafe_member(name: str) -> bool:
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        return True
    return any(part == ".." for part in normalized.split("/"))


def _archive_failure(reason: str, **extra: Any) -> ParsedTrackFile:
    return ParsedTrackFile(status=MALFORMED_ARCHIVE, format="kmz", diagnostics={"reason": reason, **extra})


def _parse_kmz(data: bytes) -> ParsedTrackFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError) as exc:
        return _archive_failure("not_a_zip_archive", error=str(exc))
    with archive:
        members = archive.infolist()
        if len(members) > KMZ_MAX_ENTRIES:
            return _archive_failure("too_many_entries", entries=len(members), max_entries=KMZ_MAX_ENTRIES)
        for member in members:
            if _unsafe_member(member.filename):
                return _archive_failure("unsafe_member_path", member=member.filename)
            if member.flag_bits & 0x1:
                return _archive_failure("encrypted_member", member=member.filename)
        total = sum(member.file_size for member in members)
        if total > KMZ_MAX_UNCOMPRESSED_BYTES:
            return ParsedTrackFile(
                status=LIMIT_EXCEEDED,
                format="kmz",
                diagnostics={"reason": "archive_too_large", "uncompressed_bytes": total},
            )
        root_kml = [m for m in members if "/" not in m.filename.replace("\\", "/") and m.filename.lower().endswith(".kml")]
        chosen = next((m for m in root_kml if m.filename.lower() == "doc.kml"), root_kml[0] if root_kml else None)
        if chosen is None:
            return ParsedTrackFile(
                status=UNSUPPORTED_GEOMETRY,
                format="kmz",
                diagnostics={"reason": "no_root_kml", "members": [m.filename for m in members]},
            )
        if chosen.file_size and (
            chosen.compress_size == 0 or chosen.file_size / chosen.compress_size > KMZ_MAX_COMPRESSION_RATIO
        ):
            return _archive_failure(
                "compression_ratio_exceeded",
                member=chosen.filename,
                max_ratio=KMZ_MAX_COMPRESSION_RATIO,
            )
        try:
            with archive.open(chosen) as handle:
                content = handle.read(chosen.file_size + 1)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError) as exc:
            return _archive_failure("unreadable_member", member=chosen.filename, error=str(exc))
        if len(content) > chosen.file_size:
            return _archive_failure("member_size_mismatch", member=chosen.filename)
    return _parse_kml(
        content,
        fmt="kmz",
        archive_diag={"kmz_member": chosen.filename, "kmz_entries": len(members)},
    )
