"""The vessel history database, apart from the application's main one.

It holds vessel identity and stays on this computer; nothing here is exported.
Reads never create it.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from skywatcher.ocean import config
from skywatcher.ocean.marinecadastre import SOURCE, DayImport, epoch
from skywatcher.ocean.models import vessel_record

_SCHEMA = """
CREATE TABLE IF NOT EXISTS days (
  day TEXT PRIMARY KEY, url TEXT NOT NULL, etag TEXT, size_bytes INTEGER NOT NULL, imported_at TEXT NOT NULL,
  raw_rows INTEGER NOT NULL, area_rows INTEGER NOT NULL, rejected_rows INTEGER NOT NULL,
  kept_rows INTEGER NOT NULL, vessels INTEGER NOT NULL, bbox TEXT NOT NULL, thin_minutes INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS positions (
  day TEXT NOT NULL REFERENCES days(day) ON DELETE CASCADE, mmsi TEXT NOT NULL, observed_epoch INTEGER NOT NULL,
  lat REAL NOT NULL, lon REAL NOT NULL, sog_kn REAL, cog_deg REAL, heading_deg REAL, nav_status INTEGER,
  PRIMARY KEY (day, mmsi, observed_epoch)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS vessels (
  day TEXT NOT NULL REFERENCES days(day) ON DELETE CASCADE, mmsi TEXT NOT NULL, vessel_name TEXT, call_sign TEXT,
  imo INTEGER, ship_type INTEGER, length_m REAL, beam_m REAL, draught_m REAL,
  PRIMARY KEY (day, mmsi)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS corridor_days (
  day TEXT NOT NULL REFERENCES days(day) ON DELETE CASCADE, corridor_id TEXT NOT NULL, vessels INTEGER NOT NULL,
  PRIMARY KEY (day, corridor_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS imports (
  day TEXT PRIMARY KEY, status TEXT NOT NULL, requested_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  bytes_done INTEGER NOT NULL DEFAULT 0, bytes_total INTEGER NOT NULL DEFAULT 0, message TEXT);
"""
# Outside every corridor. Kept as a row so the counts say what they leave out.
OUTSIDE = "outside_corridors"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _iso(value: int) -> str:
    return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class OceanStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def exists(self) -> bool:
        return self.path.is_file()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """A transaction: committed as a whole, or not at all."""

        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        try:
            conn.row_factory = sqlite3.Row
            # Takes effect on a new file only, so it has to come before the tables.
            conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(_SCHEMA)
            with conn:
                yield conn
        finally:
            conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
        try:
            conn.row_factory = sqlite3.Row
            yield conn
        finally:
            conn.close()

    def _rows(self, sql: str, values: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        if not self.exists():
            return []
        with self.read() as conn:
            return [dict(row) for row in conn.execute(sql, values)]

    # ── writes ───────────────────────────────────────────────────────────────
    def replace_day(self, result: DayImport, classify: Callable[[float, float], str | None], corridors: list[str]) -> None:
        """Store a day, replacing an earlier import of it."""

        day = result.day.isoformat()
        present: dict[str, set[str]] = {corridor: set() for corridor in [*corridors, OUTSIDE]}
        for row in result.positions:
            present[classify(row["lat"], row["lon"]) or OUTSIDE].add(row["mmsi"])
        vessels = {row["mmsi"]: row for row in result.positions}
        with self.write() as conn:
            conn.execute("DELETE FROM days WHERE day=?", (day,))
            conn.execute(
                "INSERT INTO days VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (day, result.url, result.etag, result.size_bytes, utc_now(), result.raw_rows, result.area_rows,
                 result.rejected_rows, len(result.positions), result.vessels_in_area,
                 ",".join(map(str, config.DEFAULT_BBOX)), config.THIN_MINUTES),
            )
            conn.executemany(
                "INSERT INTO positions VALUES (?,?,?,?,?,?,?,?,?)",
                ((day, r["mmsi"], epoch(r["observed_at"]), r["lat"], r["lon"], r["sog_kn"], r["cog_deg"],
                  r["heading_deg"], r["nav_status"]) for r in result.positions),
            )
            conn.executemany(
                "INSERT INTO vessels VALUES (?,?,?,?,?,?,?,?,?)",
                ((day, r["mmsi"], r["vessel_name"], r["call_sign"], r["imo"], r["ship_type"], r["length_m"],
                  r["beam_m"], r["draught_m"]) for r in vessels.values()),
            )
            conn.executemany(
                "INSERT INTO corridor_days VALUES (?,?,?)", ((day, key, len(found)) for key, found in present.items())
            )

    def remove_day(self, day: date) -> bool:
        if not self.exists():
            return False
        with self.write() as conn:
            removed = conn.execute("DELETE FROM days WHERE day=?", (day.isoformat(),)).rowcount
            conn.execute("DELETE FROM imports WHERE day=? AND status NOT IN ('QUEUED','RUNNING')", (day.isoformat(),))
        # Give the space back, so removing a day does what the operator expects.
        conn = sqlite3.connect(self.path, timeout=30)
        try:
            conn.execute("PRAGMA incremental_vacuum").fetchall()
        finally:
            conn.close()
        return bool(removed)

    # ── reads ────────────────────────────────────────────────────────────────
    def days(self) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM days ORDER BY day DESC")

    def day(self, day: date) -> dict[str, Any] | None:
        return next(iter(self._rows("SELECT * FROM days WHERE day=?", (day.isoformat(),))), None)

    def size_bytes(self) -> int:
        return self.path.stat().st_size if self.exists() else 0

    @staticmethod
    def _record(row: Mapping[str, Any]) -> dict[str, Any]:
        return vessel_record(
            {**row, "observed_at": _iso(row["observed_epoch"])}, source=SOURCE, source_tier="T1", mode="archive"
        )

    def positions_at(self, day: date, until: int, window_minutes: int) -> list[dict[str, Any]]:
        """Each vessel's last position in the ``window_minutes`` before minute ``until`` of the day."""

        midnight = epoch(f"{day.isoformat()}T00:00:00Z")
        end = midnight + until * 60
        rows = self._rows(
            "SELECT p.*, v.vessel_name, v.call_sign, v.imo, v.ship_type, v.length_m, v.beam_m, v.draught_m"
            " FROM (SELECT mmsi, MAX(observed_epoch) AS last FROM positions"
            "       WHERE day=? AND observed_epoch<=? AND observed_epoch>=? GROUP BY mmsi) m"
            " JOIN positions p ON p.day=? AND p.mmsi=m.mmsi AND p.observed_epoch=m.last"
            " JOIN vessels v ON v.day=p.day AND v.mmsi=p.mmsi ORDER BY p.mmsi",
            (day.isoformat(), end, end - window_minutes * 60, day.isoformat()),
        )
        return [self._record(row) for row in rows]

    def track(self, mmsi: str, start: date, end: date, gap_minutes: int = 30) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT * FROM positions WHERE mmsi=? AND day BETWEEN ? AND ? ORDER BY observed_epoch",
            (mmsi, start.isoformat(), end.isoformat()),
        )
        points: list[dict[str, Any]] = []
        previous: int | None = None
        for row in rows:
            at = row["observed_epoch"]
            points.append({
                "observed_at": _iso(at), "lat": row["lat"], "lon": row["lon"], "sog_kn": row["sog_kn"],
                "cog_deg": row["cog_deg"], "new_leg": previous is None or at - previous > gap_minutes * 60,
            })
            previous = at
        return points

    def corridor_days(self) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM corridor_days ORDER BY day, corridor_id")

    def imports(self) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM imports ORDER BY day DESC")
