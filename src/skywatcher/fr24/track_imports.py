"""Persistence for imported track files and their flight-corpus candidates.

An uploaded CSV/KML/KMZ/GPX track export is parsed by
:mod:`skywatcher.fpim.track_files` and stored here: one content-addressed
source row per distinct upload (with the original bytes kept verbatim), its
tracks, and their points (migration 0004, ``schemas/imported_tracks.sql``).

Each stored track is then compared with the canonical flight corpus
(``flight_corpus_*``, migration 0003) and *candidate* links are recorded:

* ``source_sha256``        -- the upload's SHA-256 equals a manifestation's.
* ``source_filename``      -- the upload's file name equals a manifestation's.
* ``callsign_time_overlap``-- the track's single source callsign equals the
  record's callsign *and* the track's UTC interval overlaps the record's.
  A callsign alone never links, and a track without UTC times never links on
  this basis.

A track whose candidates name more than one logical flight (distinct
``corpus_uid``) has all of its links marked ``conflicting``. Links are never
promoted to an identity binding, and no ``flight_corpus_*`` row is written.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from skywatcher.fpim.track_files import ParsedTrackFile, normalize_timestamp

from . import database as db
from . import database_migrations as migrations

__all__ = [
    "CANDIDATE_BASES",
    "MAX_FEATURE_POINTS",
    "MAX_TRACK_FEATURE_POINTS",
    "TrackImportError",
    "TrackImportResult",
    "import_feature_collection",
    "list_track_imports",
    "persist_track_import",
    "read_source_bytes",
    "read_track_import",
    "refresh_corpus_candidates",
]

# The shared map layer draws at most MAX_FEATURE_POINTS points over all imports,
# and at most MAX_TRACK_FEATURE_POINTS for one track; bigger tracks are thinned.
MAX_FEATURE_POINTS = 200_000
MAX_TRACK_FEATURE_POINTS = 20_000
CANDIDATE_BASES = ("source_sha256", "source_filename", "callsign_time_overlap")


class TrackImportError(db.DatabaseError):
    """Raised when a track import cannot be stored without violating its invariants."""


@dataclass(frozen=True)
class TrackImportResult:
    import_id: int
    source_sha256: str
    track_count: int
    point_count: int
    candidate_count: int
    duplicate: bool


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _basename(filename: str) -> str:
    return PurePosixPath(str(filename).replace("\\", "/")).name


# ─── Candidates ───────────────────────────────────────────────────────────────


def _manifestation_matches(
    conn: sqlite3.Connection, *, source_sha256: str, source_filename: str
) -> list[tuple[str, sqlite3.Row]]:
    """File-level matches against corpus manifestations, as (basis, row) pairs."""
    matches: list[tuple[str, sqlite3.Row]] = []
    select = """
        SELECT m.manifestation_id, m.source_filename_raw, m.source_sha256,
               r.corpus_record_id, r.corpus_uid, r.snapshot_id
        FROM flight_source_manifestations m
        JOIN flight_corpus_records r ON r.corpus_record_id = m.corpus_record_id
    """
    for row in conn.execute(select + " WHERE m.source_sha256 = ?", (source_sha256,)):
        matches.append(("source_sha256", row))
    name = _basename(source_filename)
    if name:
        rows = conn.execute(
            select + " WHERE m.source_filename_raw IS NOT NULL AND instr(m.source_filename_raw, ?) > 0",
            (name,),
        )
        for row in rows:
            if _basename(row["source_filename_raw"]) == name:
                matches.append(("source_filename", row))
    return matches


def _callsign_matches(conn: sqlite3.Connection, track: sqlite3.Row) -> list[tuple[sqlite3.Row, dict[str, Any]]]:
    callsign = (track["callsign_raw"] or "").strip()
    first, last = track["first_time_utc"], track["last_time_utc"]
    if not callsign or not first or not last:
        return []
    rows = conn.execute(
        """
        SELECT corpus_record_id, corpus_uid, snapshot_id, callsign_raw, start_time_utc, end_time_utc
        FROM flight_corpus_records
        WHERE callsign_raw IS NOT NULL AND UPPER(TRIM(callsign_raw)) = UPPER(?)
        """,
        (callsign,),
    ).fetchall()
    matches = []
    for row in rows:
        start = normalize_timestamp(row["start_time_utc"])
        end = normalize_timestamp(row["end_time_utc"])
        if start is None or end is None:
            continue
        if first <= end and start <= last:
            matches.append(
                (
                    row,
                    {
                        "track_callsign": callsign,
                        "record_callsign": row["callsign_raw"],
                        "track_interval_utc": [first, last],
                        "record_interval_utc": [start, end],
                    },
                )
            )
    return matches


def _compute_candidates(
    conn: sqlite3.Connection,
    *,
    import_id: int,
    source_sha256: str,
    source_filename: str,
    when: str,
) -> int:
    """Insert candidate rows for every track of one import. Returns rows written."""
    file_matches = _manifestation_matches(conn, source_sha256=source_sha256, source_filename=source_filename)
    tracks = conn.execute(
        """
        SELECT track_id, callsign_raw, first_time_utc, last_time_utc
        FROM imported_tracks WHERE import_id = ? ORDER BY track_index
        """,
        (import_id,),
    ).fetchall()
    written = 0
    for track in tracks:
        found: dict[tuple[int, str], tuple[str, dict[str, Any]]] = {}
        for basis, row in file_matches:
            key = (int(row["corpus_record_id"]), basis)
            evidence = found.setdefault(key, (row["corpus_uid"], {"manifestation_ids": []}))[1]
            evidence["manifestation_ids"].append(int(row["manifestation_id"]))
            evidence["matched_value"] = source_sha256 if basis == "source_sha256" else row["source_filename_raw"]
        for row, evidence in _callsign_matches(conn, track):
            found[(int(row["corpus_record_id"]), "callsign_time_overlap")] = (row["corpus_uid"], evidence)
        logical_flights = {uid for uid, _ in found.values()}
        status = "conflicting" if len(logical_flights) > 1 else "candidate"
        for (corpus_record_id, basis), (corpus_uid, evidence) in sorted(found.items()):
            conn.execute(
                """
                INSERT INTO imported_track_corpus_candidates (
                    track_id, corpus_record_id, basis, binding_status, evidence_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    int(track["track_id"]),
                    corpus_record_id,
                    basis,
                    status,
                    _canonical_json({**evidence, "corpus_uid": corpus_uid,
                                     "logical_flights_matched": len(logical_flights)}),
                    when,
                ),
            )
            written += 1
    return written


# ─── Write paths ──────────────────────────────────────────────────────────────


def _duplicate_result(conn: sqlite3.Connection, row: sqlite3.Row, digest: str) -> TrackImportResult:
    candidates = conn.execute(
        """
        SELECT COUNT(*) AS n FROM imported_track_corpus_candidates c
        JOIN imported_tracks t ON t.track_id = c.track_id WHERE t.import_id = ?
        """,
        (row["import_id"],),
    ).fetchone()["n"]
    return TrackImportResult(
        import_id=int(row["import_id"]),
        source_sha256=digest,
        track_count=int(row["track_count"]),
        point_count=int(row["point_count"]),
        candidate_count=int(candidates),
        duplicate=True,
    )


def persist_track_import(
    db_path: str | Path,
    *,
    source_bytes: bytes,
    filename: str,
    parsed: ParsedTrackFile,
    ingested_at: str | None = None,
) -> TrackImportResult:
    """Store one parsed track file atomically. Idempotent by SHA-256 of the bytes."""
    if not isinstance(source_bytes, bytes):
        raise TrackImportError("source_bytes must be bytes")
    if not parsed.ready or not parsed.segments:
        raise TrackImportError(f"only a READY parse can be stored (status {parsed.status})")
    if parsed.format is None or parsed.manifestation is None or parsed.crs is None or parsed.crs_basis is None:
        raise TrackImportError("parse is missing its format, manifestation or CRS")
    name = _basename(filename)
    if not name:
        raise TrackImportError("filename is required")

    migrations.initialize_database(db_path)
    digest = hashlib.sha256(source_bytes).hexdigest()
    when = ingested_at or _utc_now_iso()

    conn = db.connect(db_path)
    try:
        lookup = "SELECT import_id, track_count, point_count FROM imported_track_sources WHERE source_sha256 = ?"
        existing = conn.execute(lookup, (digest,)).fetchone()
        if existing is not None:
            return _duplicate_result(conn, existing, digest)

        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO imported_track_sources (
                source_sha256, source_filename, source_size_bytes, format, manifestation,
                parser_version, crs, crs_basis, track_count, point_count, diagnostics_json, ingested_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                digest,
                name,
                len(source_bytes),
                parsed.format,
                parsed.manifestation,
                parsed.parser_version,
                parsed.crs,
                parsed.crs_basis,
                len(parsed.segments),
                parsed.point_count,
                _canonical_json(parsed.diagnostics),
                when,
            ),
        )
        if cursor.rowcount == 0:
            conn.rollback()
            raced = conn.execute(lookup, (digest,)).fetchone()
            if raced is None:
                raise TrackImportError("duplicate SHA insert was ignored but no import could be read back")
            return _duplicate_result(conn, raced, digest)
        import_id = int(cursor.lastrowid or 0)
        conn.execute(
            "INSERT INTO imported_track_source_blobs (source_sha256, bytes) VALUES (?, ?)",
            (digest, sqlite3.Binary(source_bytes)),
        )
        for segment in parsed.segments:
            min_lon, min_lat, max_lon, max_lat = segment.bbox
            track_cursor = conn.execute(
                """
                INSERT INTO imported_tracks (
                    import_id, track_index, label_raw, callsign_raw, registration_raw, icao24_raw,
                    aircraft_type_raw, identity_status, identity_json, time_basis,
                    first_time_utc, last_time_utc, point_count, min_lon, min_lat, max_lon, max_lat
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    import_id,
                    segment.index,
                    segment.label,
                    segment.callsign,
                    segment.registration,
                    segment.icao24,
                    segment.aircraft_type,
                    segment.identity_status,
                    _canonical_json({k: list(v) for k, v in segment.identity_values.items()}),
                    segment.time_basis,
                    segment.first_time_utc,
                    segment.last_time_utc,
                    len(segment.points),
                    min_lon,
                    min_lat,
                    max_lon,
                    max_lat,
                ),
            )
            track_id = int(track_cursor.lastrowid or 0)
            conn.executemany(
                """
                INSERT INTO imported_track_points (
                    track_id, seq, latitude, longitude, altitude_raw, altitude_unit,
                    timestamp_raw, timestamp_utc, speed_raw, heading_raw
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (track_id, seq, p.lat, p.lon, p.altitude_raw, p.altitude_unit,
                     p.timestamp_raw, p.timestamp_utc, p.speed_raw, p.heading_raw)
                    for seq, p in enumerate(segment.points)
                ],
            )

        stored_points = conn.execute(
            """
            SELECT COUNT(*) AS n FROM imported_track_points p
            JOIN imported_tracks t ON t.track_id = p.track_id WHERE t.import_id = ?
            """,
            (import_id,),
        ).fetchone()["n"]
        if stored_points != parsed.point_count:
            raise TrackImportError(
                f"point conservation failed: expected {parsed.point_count}, persisted {stored_points}"
            )
        stored_bytes = conn.execute(
            "SELECT bytes FROM imported_track_source_blobs WHERE source_sha256 = ?", (digest,)
        ).fetchone()["bytes"]
        if hashlib.sha256(bytes(stored_bytes)).hexdigest() != digest:
            raise TrackImportError("source bytes read-back does not match their SHA-256")

        candidates = _compute_candidates(
            conn, import_id=import_id, source_sha256=digest, source_filename=name, when=when
        )
        conn.commit()
        return TrackImportResult(
            import_id=import_id,
            source_sha256=digest,
            track_count=len(parsed.segments),
            point_count=parsed.point_count,
            candidate_count=candidates,
            duplicate=False,
        )
    except (sqlite3.Error, TrackImportError) as exc:
        conn.rollback()
        if isinstance(exc, TrackImportError):
            raise
        raise TrackImportError(f"track import persistence failed: {exc}") from exc
    finally:
        conn.close()


def refresh_corpus_candidates(db_path: str | Path, *, refreshed_at: str | None = None) -> dict[str, int]:
    """Recompute every import's corpus candidates, e.g. after a new corpus snapshot.

    Candidate rows are derived data, so they are replaced in one transaction.
    A missing database is reported as empty and is not created.
    """
    if not Path(db_path).is_file():
        return {"imports": 0, "tracks": 0, "candidates": 0}
    migrations.initialize_database(db_path)
    when = refreshed_at or _utc_now_iso()
    conn = db.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM imported_track_corpus_candidates")
        sources = conn.execute(
            "SELECT import_id, source_sha256, source_filename FROM imported_track_sources ORDER BY import_id"
        ).fetchall()
        written = 0
        for source in sources:
            written += _compute_candidates(
                conn,
                import_id=int(source["import_id"]),
                source_sha256=source["source_sha256"],
                source_filename=source["source_filename"],
                when=when,
            )
        tracks = conn.execute("SELECT COUNT(*) AS n FROM imported_tracks").fetchone()["n"]
        conn.commit()
        return {"imports": len(sources), "tracks": int(tracks), "candidates": written}
    except sqlite3.Error as exc:
        conn.rollback()
        raise TrackImportError(f"candidate refresh failed: {exc}") from exc
    finally:
        conn.close()


# ─── Read paths (never create or migrate the database) ───────────────────────


def _open_readonly(db_path: str | Path) -> sqlite3.Connection | None:
    if not Path(db_path).is_file():
        return None
    conn = db.connect(db_path, readonly=True)
    present = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'imported_track_corpus_candidates'"
    ).fetchone()
    if present is None:
        conn.close()
        return None
    return conn


def _candidate_rows(conn: sqlite3.Connection, track_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    out: dict[int, list[dict[str, Any]]] = {track_id: [] for track_id in track_ids}
    if not track_ids:
        return out
    marks = ",".join("?" for _ in track_ids)
    rows = conn.execute(
        f"""
        SELECT c.candidate_id, c.track_id, c.corpus_record_id, c.basis, c.binding_status,
               c.evidence_json, c.created_at, r.corpus_uid, r.snapshot_id, r.callsign_raw,
               r.start_time_utc, r.end_time_utc, r.source_flight_id_raw
        FROM imported_track_corpus_candidates c
        JOIN flight_corpus_records r ON r.corpus_record_id = c.corpus_record_id
        WHERE c.track_id IN ({marks})
        ORDER BY c.track_id, c.corpus_record_id, c.basis
        """,
        track_ids,
    ).fetchall()
    for row in rows:
        item = dict(row)
        item["evidence"] = json.loads(item.pop("evidence_json"))
        out[int(row["track_id"])].append(item)
    return out


def _candidate_status(candidates: list[dict[str, Any]]) -> str:
    if any(c["binding_status"] == "conflicting" for c in candidates):
        return "conflicting"
    return "candidate" if candidates else "none"


def list_track_imports(db_path: str | Path) -> list[dict[str, Any]]:
    """Every import, newest first, without diagnostics or bytes."""
    conn = _open_readonly(db_path)
    if conn is None:
        return []
    try:
        rows = conn.execute(
            """
            SELECT s.import_id, s.source_sha256, s.source_filename, s.source_size_bytes, s.format,
                   s.manifestation, s.parser_version, s.crs, s.crs_basis, s.track_count,
                   s.point_count, s.ingested_at,
                   (SELECT COUNT(*) FROM imported_track_corpus_candidates c
                      JOIN imported_tracks t ON t.track_id = c.track_id
                     WHERE t.import_id = s.import_id) AS candidate_count,
                   (SELECT COUNT(*) FROM imported_track_corpus_candidates c
                      JOIN imported_tracks t ON t.track_id = c.track_id
                     WHERE t.import_id = s.import_id AND c.binding_status = 'conflicting') AS conflicting_count
            FROM imported_track_sources s
            ORDER BY s.import_id DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def read_track_import(db_path: str | Path, import_id: int) -> dict[str, Any] | None:
    """One import's provenance, tracks and corpus candidates, or None."""
    conn = _open_readonly(db_path)
    if conn is None:
        return None
    try:
        source = conn.execute(
            "SELECT * FROM imported_track_sources WHERE import_id = ?", (import_id,)
        ).fetchone()
        if source is None:
            return None
        tracks = conn.execute(
            "SELECT * FROM imported_tracks WHERE import_id = ? ORDER BY track_index", (import_id,)
        ).fetchall()
        candidates = _candidate_rows(conn, [int(t["track_id"]) for t in tracks])
        record = dict(source)
        record["diagnostics"] = json.loads(record.pop("diagnostics_json"))
        out_tracks = []
        for track in tracks:
            item = dict(track)
            item["identity_values"] = json.loads(item.pop("identity_json"))
            item["candidates"] = candidates[int(track["track_id"])]
            item["candidate_status"] = _candidate_status(item["candidates"])
            out_tracks.append(item)
        return {"import": record, "tracks": out_tracks}
    finally:
        conn.close()


def read_source_bytes(db_path: str | Path, import_id: int) -> dict[str, Any] | None:
    """The original upload: file name, format, SHA-256 and exact bytes, or None."""
    conn = _open_readonly(db_path)
    if conn is None:
        return None
    try:
        row = conn.execute(
            """
            SELECT s.source_filename, s.format, s.source_sha256, b.bytes
            FROM imported_track_sources s
            JOIN imported_track_source_blobs b ON b.source_sha256 = s.source_sha256
            WHERE s.import_id = ?
            """,
            (import_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "filename": row["source_filename"],
            "format": row["format"],
            "sha256": row["source_sha256"],
            "bytes": bytes(row["bytes"]),
        }
    finally:
        conn.close()


def _track_point_share(counts: list[int], budget: int, cap: int) -> int:
    """The largest share ``s`` in [2, cap] with ``sum(min(n, s)) <= budget``; 0 if even 2 does not fit."""

    def drawn(share: int) -> int:
        return sum(min(count, share) for count in counts)

    if drawn(cap) <= budget:
        return cap
    if drawn(2) > budget:
        return 0
    low, high = 2, cap
    while low < high:
        middle = (low + high + 1) // 2
        if drawn(middle) <= budget:
            low = middle
        else:
            high = middle - 1
    return low


def _thin(rows: list[Any], keep: int) -> list[Any]:
    """``keep`` (at least 2) evenly spaced rows, the first and last included."""
    if keep >= len(rows):
        return rows
    last = len(rows) - 1
    return [rows[round(index * last / (keep - 1))] for index in range(keep)]


def import_feature_collection(
    db_path: str | Path,
    import_id: int | None = None,
    *,
    max_points: int | None = MAX_FEATURE_POINTS,
    max_track_points: int | None = MAX_TRACK_FEATURE_POINTS,
) -> dict[str, Any]:
    """Stored tracks as GeoJSON LineStrings ([lon, lat]), newest import first.

    With the default limits (the shared map layer) every track is drawn. A
    track with more points than its share (``max_points`` spread evenly over
    the tracks, at most ``max_track_points``) is thinned to evenly spaced
    points, first and last kept, and its properties say ``simplified`` and
    ``rendered_point_count``. Only when two points per track would exceed
    ``max_points`` are the oldest tracks left out; the collection then says
    ``truncated`` and ``omitted_track_count``. Pass ``None`` for both limits to
    get every stored point (the per-import GeoJSON export). Altitude stays in
    the point rows, because its unit can be unknown.
    """
    empty: dict[str, Any] = {"type": "FeatureCollection", "features": [], "truncated": False, "omitted_track_count": 0}
    conn = _open_readonly(db_path)
    if conn is None:
        return empty
    try:
        params: tuple[Any, ...] = ()
        where = ""
        if import_id is not None:
            where, params = "WHERE t.import_id = ?", (import_id,)
        tracks = conn.execute(
            f"""
            SELECT t.*, s.source_filename, s.source_sha256, s.format, s.manifestation, s.crs, s.crs_basis
            FROM imported_tracks t
            JOIN imported_track_sources s ON s.import_id = t.import_id
            {where}
            ORDER BY t.import_id DESC, t.track_index
            """,
            params,
        ).fetchall()
        chosen = list(tracks)
        share = max_track_points
        if max_points is not None:
            cap = max_points if max_track_points is None else min(max_track_points, max_points)
            share = _track_point_share([int(t["point_count"]) for t in chosen], max_points, cap)
            if share == 0:  # more tracks than the budget can draw at two points each
                chosen, share = chosen[: max_points // 2], 2
        omitted = len(tracks) - len(chosen)
        candidates = _candidate_rows(conn, [int(t["track_id"]) for t in chosen])
        features = []
        for track in chosen:
            rows = conn.execute(
                "SELECT longitude, latitude FROM imported_track_points WHERE track_id = ? ORDER BY seq",
                (track["track_id"],),
            ).fetchall()
            if share is not None:
                rows = _thin(rows, share)
            coordinates = [[row["longitude"], row["latitude"]] for row in rows]
            track_candidates = candidates[int(track["track_id"])]
            features.append(
                {
                    "type": "Feature",
                    "id": int(track["track_id"]),
                    "geometry": {"type": "LineString", "coordinates": coordinates},
                    "properties": {
                        "track_id": int(track["track_id"]),
                        "import_id": int(track["import_id"]),
                        "track_index": int(track["track_index"]),
                        "source_filename": track["source_filename"],
                        "source_sha256": track["source_sha256"],
                        "format": track["format"],
                        "manifestation": track["manifestation"],
                        "crs": track["crs"],
                        "crs_basis": track["crs_basis"],
                        "label_raw": track["label_raw"],
                        "callsign_raw": track["callsign_raw"],
                        "registration_raw": track["registration_raw"],
                        "icao24_raw": track["icao24_raw"],
                        "aircraft_type_raw": track["aircraft_type_raw"],
                        "identity_status": track["identity_status"],
                        "time_basis": track["time_basis"],
                        "point_count": int(track["point_count"]),
                        "rendered_point_count": len(coordinates),
                        "simplified": len(coordinates) < int(track["point_count"]),
                        "first_time_utc": track["first_time_utc"],
                        "last_time_utc": track["last_time_utc"],
                        "candidate_status": _candidate_status(track_candidates),
                        "candidate_count": len(track_candidates),
                    },
                }
            )
        return {
            "type": "FeatureCollection",
            "features": features,
            "truncated": omitted > 0,
            "omitted_track_count": omitted,
        }
    finally:
        conn.close()
