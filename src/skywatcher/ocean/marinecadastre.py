"""NOAA MarineCadastre daily AIS files, reduced to Puerto Rico waters.

A day is about 250 MB compressed and covers all US waters. It is read as a
stream: decompressed, filtered to the area and thinned while it downloads, so
the file is never written to disk.
"""

from __future__ import annotations

import csv
import io
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from xml.etree.ElementTree import ParseError

import zstandard
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from skywatcher.ocean import config
from skywatcher.ocean.models import InvalidPosition, vessel_record

SOURCE = "marinecadastre"
ATTRIBUTION = (
    "NOAA Office for Coastal Management and BOEM, MarineCadastre AIS vessel traffic data "
    "(https://hub.marinecadastre.gov/pages/vesseltraffic)"
)
COLUMNS = (
    "mmsi", "base_date_time", "longitude", "latitude", "sog", "cog", "heading", "vessel_name", "imo",
    "call_sign", "vessel_type", "status", "length", "width", "draft", "cargo", "transceiver",
)
LISTING_TTL_S = 3600.0
_CHUNK = 1 << 20
# Whichever of these a later row reports is used for the whole day: AIS sends
# them apart from positions, so single rows often lack them.
STATIC_FIELDS = ("vessel_name", "call_sign", "imo", "ship_type", "length_m", "beam_m", "draught_m")


class ArchiveError(RuntimeError):
    """The archive could not be read. The message is safe to show."""


class ImportCancelled(Exception):
    """The operator cancelled this day."""


@dataclass(frozen=True)
class DayImport:
    """One day's kept positions and what was read to get them."""

    day: date
    url: str
    etag: str | None
    size_bytes: int
    raw_rows: int
    area_rows: int
    rejected_rows: int
    vessels_in_area: int
    positions: list[dict[str, Any]]


def day_url(day: date) -> str:
    return f"{config.MARINECADASTRE_BASE}/csv2/csv{day:%Y}/ais-{day:%Y-%m-%d}.csv.zst"


def _open(url: str):
    if not url.startswith("https://"):
        raise ArchiveError("The archive address must use https.")
    request = urllib.request.Request(url, headers={"User-Agent": config.OPENWATERS_USER_AGENT})
    try:
        return urllib.request.urlopen(request, timeout=60)  # noqa: S310 - https only, checked above
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ArchiveError("NOAA has not published this day.") from exc
        raise ArchiveError(f"The NOAA archive answered HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ArchiveError("The NOAA archive could not be reached.") from exc


def archive_years() -> range:
    """Years whose files can be imported."""

    return range(config.MARINECADASTRE_FIRST_YEAR, datetime.now(timezone.utc).year + 1)


class ArchiveIndex:
    """Published days and their sizes, by year."""

    def __init__(self, opener: Callable[[str], Any] = _open, clock: Callable[[], float] = time.monotonic):
        self._opener = opener
        self._clock = clock
        self._lock = threading.Lock()
        self._years: dict[int, tuple[float, dict[str, int]]] = {}

    def days(self, year: int) -> dict[str, int]:
        """``{"2026-09-15": 289933242, ...}`` for one year; empty when none is published."""

        # The caller's value only selects a year; the address is built from ours.
        listed = next((known for known in archive_years() if known == year), None)
        if listed is None:
            raise ArchiveError("Files of this year cannot be imported.")
        with self._lock:
            cached = self._years.get(listed)
            if cached and self._clock() - cached[0] < LISTING_TTL_S:
                return cached[1]
            url = f"{config.MARINECADASTRE_BASE}?restype=container&comp=list&prefix=csv2/csv{listed}/&maxresults=5000"
            try:
                with self._opener(url) as response:
                    root = fromstring(response.read(8 << 20).decode("utf-8-sig"))
            except (ParseError, DefusedXmlException, UnicodeDecodeError, OSError) as exc:
                raise ArchiveError("The NOAA file list could not be read.") from exc
            found: dict[str, int] = {}
            for blob in root.iter("Blob"):
                name = blob.findtext("Name") or ""
                size = blob.findtext("Properties/Content-Length") or ""
                stem = name.rpartition("/")[2]
                if stem.startswith("ais-") and stem.endswith(".csv.zst") and size.isdigit():
                    try:
                        found[date.fromisoformat(stem[4:14]).isoformat()] = int(size)
                    except ValueError:
                        continue
            self._years[listed] = (self._clock(), found)
            return found


class _Counted(io.RawIOBase):
    """Counts compressed bytes, reports them, and stops when cancelled."""

    def __init__(self, stream: Any, on_bytes: Callable[[int], None], cancelled: Callable[[], bool]):
        self._stream, self._on_bytes, self._cancelled = stream, on_bytes, cancelled
        self.total = 0

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        if self._cancelled():
            raise ImportCancelled
        data = self._stream.read(min(len(buffer), _CHUNK))
        buffer[: len(data)] = data
        self.total += len(data)
        self._on_bytes(self.total)
        return len(data)


def _number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


def _record(line: bytes, day: date) -> dict[str, Any]:
    fields = next(csv.reader([line.decode("utf-8", "replace")]))
    if len(fields) != len(COLUMNS):
        raise InvalidPosition("wrong number of columns")
    row = dict(zip(COLUMNS, fields, strict=True))
    record = vessel_record(
        {
            "mmsi": row["mmsi"],
            "observed_at": f"{row['base_date_time']}Z",
            "lat": _number(row["latitude"]),
            "lon": _number(row["longitude"]),
            "sog_kn": _number(row["sog"]),
            "cog_deg": _number(row["cog"]),
            "heading_deg": _number(row["heading"]),
            "nav_status": _number(row["status"]),
            "vessel_name": row["vessel_name"],
            "call_sign": row["call_sign"],
            "imo": _number(row["imo"].upper().removeprefix("IMO")),
            "ship_type": _number(row["vessel_type"]),
            "length_m": _number(row["length"]),
            "beam_m": _number(row["width"]),
            "draught_m": _number(row["draft"]),
        },
        source=SOURCE, source_tier="T1", mode="archive",
    )
    if record["observed_at"][:10] != day.isoformat():
        raise InvalidPosition("position is from another day")
    return record


def _lines(stream: Any) -> Iterator[bytes]:
    reader = zstandard.ZstdDecompressor().stream_reader(stream, read_across_frames=True)
    return iter(io.BufferedReader(reader, _CHUNK))


def read_day(
    day: date,
    *,
    opener: Callable[[str], Any] = _open,
    on_progress: Callable[[int, int], None] = lambda done, total: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> DayImport:
    """Read one day. Raises ArchiveError, or ImportCancelled; never returns part of a day."""

    if day.year < config.MARINECADASTRE_FIRST_YEAR:
        raise ArchiveError(f"Only files from {config.MARINECADASTRE_FIRST_YEAR} on can be imported.")
    west, south, east, north = config.DEFAULT_BBOX
    url = day_url(day)
    raw = area = rejected = 0
    seen: set[str] = set()
    kept: dict[tuple[str, int], dict[str, Any]] = {}
    static: dict[str, dict[str, Any]] = {}
    try:
        with opener(url) as response:
            size = int(response.headers.get("Content-Length") or 0)
            etag = response.headers.get("ETag")
            source = _Counted(response, lambda done: on_progress(done, size), cancelled)
            lines = _lines(source)
            header = next(lines, b"").decode("utf-8-sig", "replace").strip()
            if not header:
                raise ArchiveError("The download was interrupted.")
            if tuple(header.split(",")) != COLUMNS:
                raise ArchiveError("The columns of this NOAA file have changed; it was not imported.")
            for line in lines:
                raw += 1
                # The first four columns never contain a quoted comma; parsing the
                # other nine million rows of a day would only slow this down.
                head = line.split(b",", 4)
                try:
                    lon, lat = float(head[2]), float(head[3])
                except (IndexError, ValueError):
                    rejected += 1
                    continue
                if not (west <= lon <= east and south <= lat <= north):
                    continue
                area += 1
                try:
                    record = _record(line, day)
                except (InvalidPosition, csv.Error):
                    rejected += 1
                    continue
                mmsi = record["mmsi"]
                seen.add(mmsi)
                known = static.setdefault(mmsi, {})
                known.update({key: record[key] for key in STATIC_FIELDS if record[key] is not None})
                clock = record["observed_at"]
                bucket = (int(clock[11:13]) * 60 + int(clock[14:16])) // config.THIN_MINUTES
                current = kept.get((mmsi, bucket))
                # Rows are not in time order.
                if current is None or clock < current["observed_at"]:
                    kept[mmsi, bucket] = record
    except zstandard.ZstdError as exc:
        raise ArchiveError("The NOAA file is damaged; it was not imported.") from exc
    except (OSError, EOFError) as exc:
        raise ArchiveError("The download was interrupted.") from exc
    if size and source.total != size:
        raise ArchiveError("The download was interrupted.")
    positions = [{**record, **static[record["mmsi"]]} for _, record in sorted(kept.items())]
    return DayImport(day, url, etag, source.total, raw, area, rejected, len(seen), positions)


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


def epoch(observed_at: str) -> int:
    return int(datetime.fromisoformat(observed_at.replace("Z", "+00:00")).timestamp())
