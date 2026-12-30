"""Imports NOAA days in the background, one at a time."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable, Iterable
from datetime import date
from typing import Any

from skywatcher.ocean import config
from skywatcher.ocean.marinecadastre import ArchiveError, DayImport, ImportCancelled, read_day
from skywatcher.ocean.store import OceanStore, utc_now

logger = logging.getLogger(__name__)
_PROGRESS_EVERY_S = 1.0


class HistoryJobs:
    """The import queue. Its state is the ``imports`` table, one row per day.

    An import never resumes by itself after a restart: a day is a large download,
    so the operator decides. Days left unfinished are marked INTERRUPTED.
    """

    def __init__(
        self,
        store: OceanStore,
        classify: Callable[[float, float], str | None],
        corridors: list[str],
        reader: Callable[..., DayImport] = read_day,
    ):
        self.store = store
        self._classify, self._corridors, self._reader = classify, corridors, reader
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        if store.exists():
            with store.write() as conn:
                conn.execute(
                    "UPDATE imports SET status='INTERRUPTED', message='The application closed during this import.',"
                    " updated_at=? WHERE status IN ('QUEUED','RUNNING')", (utc_now(),),
                )

    def request(self, days: Iterable[date]) -> None:
        now = utc_now()
        with self._lock:
            with self.store.write() as conn:
                conn.executemany(
                    "INSERT INTO imports (day,status,requested_at,updated_at) VALUES (?,'QUEUED',?,?)"
                    " ON CONFLICT(day) DO UPDATE SET status='QUEUED', requested_at=excluded.requested_at,"
                    " updated_at=excluded.updated_at, bytes_done=0, bytes_total=0, message=NULL"
                    " WHERE imports.status NOT IN ('QUEUED','RUNNING')",
                    [(day.isoformat(), now, now) for day in days],
                )
            # Started under the lock, which the worker takes before it stops, so a
            # request can never land behind a worker that has just given up.
            if self._worker is None:
                self._worker = threading.Thread(target=self._drain, daemon=True, name="ocean-history-import")
                self._worker.start()

    def cancel(self) -> int:
        """Stop the running day within a second or so, and forget the ones not started.

        Only the stopped day keeps a row, so that it can be tried again.
        """

        if not self.store.exists():
            return 0
        with self.store.write() as conn:
            waiting = conn.execute("DELETE FROM imports WHERE status='QUEUED'").rowcount
            running = conn.execute(
                "UPDATE imports SET status='CANCELLED', message=NULL, updated_at=? WHERE status='RUNNING'",
                (utc_now(),),
            ).rowcount
            return waiting + running

    def join(self, timeout: float | None = None) -> None:
        worker = self._worker
        if worker is not None:
            worker.join(timeout)

    def _next(self) -> date | None:
        with self._lock:
            with self.store.write() as conn:
                row = conn.execute("SELECT day FROM imports WHERE status='QUEUED' ORDER BY day LIMIT 1").fetchone()
                if row is not None:
                    conn.execute("UPDATE imports SET status='RUNNING', updated_at=? WHERE day=?", (utc_now(), row["day"]))
                    return date.fromisoformat(row["day"])
            self._worker = None
            return None

    def _drain(self) -> None:
        try:
            while (day := self._next()) is not None:
                self._run(day)
        except Exception:
            logger.exception("ocean history import stopped")
            with self._lock:
                self._worker = None

    def _finish(self, day: date, status: str, message: str | None = None) -> None:
        with self.store.write() as conn:
            conn.execute(
                "UPDATE imports SET status=?, message=?, updated_at=?,"
                " bytes_done=CASE WHEN ?='DONE' THEN bytes_total ELSE bytes_done END WHERE day=? AND status='RUNNING'",
                (status, message, utc_now(), status, day.isoformat()),
            )

    def _running(self, day: date) -> bool:
        with self.store.read() as conn:
            row = conn.execute("SELECT status FROM imports WHERE day=?", (day.isoformat(),)).fetchone()
        return row is not None and row["status"] == "RUNNING"

    def _run(self, day: date) -> None:
        last = 0.0
        stopped = False

        def progress(done: int, total: int) -> None:
            nonlocal last, stopped
            if time.monotonic() - last < _PROGRESS_EVERY_S:
                return
            last = time.monotonic()
            with self.store.write() as conn:
                changed = conn.execute(
                    "UPDATE imports SET bytes_done=?, bytes_total=?, updated_at=? WHERE day=? AND status='RUNNING'",
                    (done, total, utc_now(), day.isoformat()),
                ).rowcount
            stopped = changed == 0

        try:
            if shutil.disk_usage(self.store.path.parent).free < config.MIN_FREE_BYTES:
                raise ArchiveError("Less than 500 MB of disk space is free.")
            result: Any = self._reader(day, on_progress=progress, cancelled=lambda: stopped)
            if not self._running(day):
                return
            self.store.replace_day(result, self._classify, self._corridors)
            self._finish(day, "DONE")
        except ImportCancelled:
            return
        except ArchiveError as exc:
            logger.warning("ocean history %s failed: %s (%s)", day, exc, exc.__cause__)
            self._finish(day, "FAILED", str(exc))
        except Exception:
            logger.exception("ocean history %s failed", day)
            self._finish(day, "FAILED", "The import failed; details are in the backend log.")
