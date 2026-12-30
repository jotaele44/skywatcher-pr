"""
ADS-B feed — persistence sink.

Writes polled :class:`~adsb.models.StateVector` rows into the FR24 SQLite
database's ``adsb_state_vectors`` table (migration 0002; see
``schemas/adsb_state_vectors.sql``), through the same
``skywatcher.fr24.database`` connection/migration machinery the rest of the
FR24 pipeline uses. Never raises on a persistence failure — a sink error must
not fail the poll itself; see ``persist_batch``'s return value instead.
"""

from __future__ import annotations

import sqlite3
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
for _p in (_REPO_ROOT, _REPO_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from skywatcher.fr24 import database as db  # noqa: E402
from skywatcher.fr24 import database_migrations as migrations  # noqa: E402

from . import config  # noqa: E402
from .models import StateVector  # noqa: E402


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _retention_cutoff_iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


_INSERT = """
    INSERT INTO adsb_state_vectors (
        provider, icao24, callsign, origin_country, time_position, last_contact,
        longitude, latitude, baro_altitude_m, on_ground, velocity_mps, true_track_deg,
        vertical_rate_mps, geo_altitude_m, squawk, position_source, batch_id, polled_at,
        registration, aircraft_type, db_flags, source_type, sources, license, position_conflict
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def _row(s: StateVector, batch_id: int | None, polled_at: str) -> tuple[Any, ...]:
    return (
        s.provider, s.icao24, s.callsign, s.origin_country, s.time_position, s.last_contact,
        s.longitude, s.latitude, s.baro_altitude, int(s.on_ground), s.velocity, s.true_track,
        s.vertical_rate, s.geo_altitude, s.squawk, s.position_source, batch_id, polled_at,
        s.registration, s.aircraft_type, s.db_flags, s.source_type,
        ",".join(s.sources) if s.sources else None, s.license, int(s.position_conflict),
    )


def _open_batch(conn: sqlite3.Connection, source_ref: str, n_inputs: int) -> int | None:
    return conn.execute(
        "INSERT INTO ingestion_batches (batch_kind, source_ref, started_at, status, n_inputs) "
        "VALUES (?, ?, ?, 'in_progress', ?)",
        ("adsb_poll", source_ref, _utc_now_iso(), n_inputs),
    ).lastrowid


def _prune(conn: sqlite3.Connection) -> None:
    if config.RETENTION_DAYS > 0:
        conn.execute(
            "DELETE FROM adsb_state_vectors WHERE polled_at < ?",
            (_retention_cutoff_iso(config.RETENTION_DAYS),),
        )


def persist_batch(
    states: list[StateVector],
    *,
    db_path: str | Path | None = None,
    source_ref: str = "adsb-poll",
) -> dict[str, Any]:
    """Persist ``states`` as one ingestion batch. Returns a result dict.

    Keys: ``persisted`` (bool), ``n_written`` (int), ``batch_id`` (int|None),
    ``errors`` (list[str]). Applies pending migrations idempotently before
    writing, so a fresh database gets ``adsb_state_vectors`` created on first
    use.
    """
    path = Path(db_path) if db_path else db.resolve_db_path(config.SKYWATCHER_DB or None)
    try:
        conn = db.connect(path)
    except db.DatabaseError as exc:
        return {"persisted": False, "n_written": 0, "batch_id": None, "errors": [str(exc)]}

    try:
        migrations.apply_migrations(conn)
        batch_id = _open_batch(conn, source_ref, len(states))
        now = _utc_now_iso()
        conn.executemany(_INSERT, [_row(s, batch_id, now) for s in states])

        conn.execute(
            "UPDATE ingestion_batches SET status='completed', ended_at=?, "
            "n_processed=? WHERE batch_id=?",
            (_utc_now_iso(), len(states), batch_id),
        )

        # Every batch, empty ones included, so a quiet poll still bounds the table.
        _prune(conn)

        conn.commit()
        return {"persisted": True, "n_written": len(states), "batch_id": batch_id, "errors": []}
    except Exception as exc:  # noqa: BLE001 - persistence must never raise
        conn.rollback()
        return {"persisted": False, "n_written": 0, "batch_id": None, "errors": [str(exc)]}
    finally:
        conn.close()


class RecorderSink:
    """Append-only writer the recorder keeps open while it runs.

    One ingestion batch per hour instead of one per write, pruning once an hour,
    and the collection log. Methods raise ``sqlite3.Error``/``DatabaseError``;
    the collector reports the failure and carries on.
    """

    BATCH_S = 3600.0

    def __init__(self, db_path: str | Path, *, source_ref: str = "adsb-collector") -> None:
        self.path = Path(db_path)
        self.source_ref = source_ref
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self._batch_id: int | None = None
        self._batch_started = float("-inf")
        self._batch_rows = 0
        self._log_rows: dict[str, tuple[int, str]] = {}

    def open(self) -> None:
        with self._lock:
            if self._conn is not None:
                return
            conn = db.connect(self.path, check_same_thread=False)
            try:
                migrations.apply_migrations(conn)
            except Exception:
                conn.close()
                raise
            self._conn = conn

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self.open()
        assert self._conn is not None
        return self._conn

    def write(self, states: list[StateVector], now_s: float) -> int:
        with self._lock:
            conn = self._connection()
            try:
                if now_s - self._batch_started >= self.BATCH_S:
                    self._close_batch(conn)
                    self._batch_id = _open_batch(conn, self.source_ref, 0)
                    self._batch_started = now_s
                    self._batch_rows = 0
                    _prune(conn)
                if states:
                    now = _utc_now_iso()
                    conn.executemany(_INSERT, [_row(s, self._batch_id, now) for s in states])
                    self._batch_rows += len(states)
                conn.commit()
            except sqlite3.Error:
                conn.rollback()
                self._batch_started = float("-inf")  # its batch row was rolled back too
                self._batch_id = None
                raise
            return len(states)

    def note_state(self, source: str, up: bool, now_s: float) -> None:
        """Extend this source's current stretch, or start a new one."""

        state = "up" if up else "down"
        with self._lock:
            conn = self._connection()
            try:
                current = self._log_rows.get(source)
                if current and current[1] == state:
                    conn.execute("UPDATE adsb_collection_log SET ended_at = ? WHERE id = ?", (int(now_s), current[0]))
                else:
                    cursor = conn.execute(
                        "INSERT INTO adsb_collection_log (source, state, started_at, ended_at) VALUES (?, ?, ?, ?)",
                        (source, state, int(now_s), int(now_s)),
                    )
                    self._log_rows[source] = (int(cursor.lastrowid or 0), state)
                conn.commit()
            except sqlite3.Error:
                conn.rollback()
                self._log_rows.pop(source, None)
                raise

    def _close_batch(self, conn: sqlite3.Connection) -> None:
        if self._batch_id is not None:
            conn.execute(
                "UPDATE ingestion_batches SET status='completed', ended_at=?, n_inputs=?, n_processed=? "
                "WHERE batch_id=?",
                (_utc_now_iso(), self._batch_rows, self._batch_rows, self._batch_id),
            )
            self._batch_id = None

    def close(self) -> None:
        with self._lock:
            if self._conn is None:
                return
            try:
                self._close_batch(self._conn)
                self._conn.commit()
            finally:
                self._conn.close()
                self._conn = None
                self._log_rows.clear()
                self._batch_started = float("-inf")
