"""Imported track files API (CSV, KML, KMZ, GPX).

  GET  /api/tracks/imported                        imports, newest first
  GET  /api/tracks/imported/{import_id}            provenance, tracks and corpus candidates
  GET  /api/tracks/imported/{import_id}.geojson    that import's tracks as GeoJSON LineStrings
  GET  /api/tracks/imported/{import_id}/source     the original file, byte for byte
  POST /api/tracks/imported                        {source_bytes_base64, source_filename}
  POST /api/tracks/imported/bindings/refresh       recompute corpus candidates

The upload is parsed server-side (skywatcher.fpim.track_files) and stored by
SHA-256 with its original bytes (skywatcher.fr24.track_imports). A file whose
parse is not READY is refused with 422 and nothing is stored. Links to the
flight corpus are candidates only; nothing here binds identity.

Reads never create the database. The two POST routes sit behind the app's
write guard: main.py binds :func:`require_track_import_access` to it through
``app.dependency_overrides``, and the database with
:func:`bind_track_import_db`, so this module never imports main.
"""

from __future__ import annotations

import base64
import binascii
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse

from skywatcher.fpim.track_files import MAX_SOURCE_BYTES, parse_track_file, track_file_format
from skywatcher.fr24.track_imports import (
    TrackImportError,
    import_feature_collection,
    list_track_imports,
    persist_track_import,
    read_source_bytes,
    read_track_import,
    refresh_corpus_candidates,
)

router = APIRouter(prefix="/api/tracks/imported", tags=["tracks"])

# The same limit (and environment override) as the Flight Archive corpus import,
# never above what the parser accepts.
MAX_UPLOAD_BYTES = min(
    int(os.environ.get("SKYWATCHER_CORPUS_IMPORT_MAX_BYTES", str(64 * 1024 * 1024))),
    MAX_SOURCE_BYTES,
)

MEDIA_TYPES = {
    "csv": "text/csv",
    "kml": "application/vnd.google-earth.kml+xml",
    "kmz": "application/vnd.google-earth.kmz",
    "gpx": "application/gpx+xml",
}


def require_track_import_access() -> None:
    """Placeholder guard; fails closed until server/backend/main.py overrides it."""
    raise HTTPException(status_code=503, detail="Track import access is not configured")


# The database, bound by server/backend/main.py. Unbound, every route answers 503.
_database: Callable[[], Path] | None = None


def bind_track_import_db(provider: Callable[[], Path]) -> None:
    """Point the routes at a database; main.py passes ``lambda: ADSB_DB``."""
    global _database
    _database = provider


def track_import_db_path() -> Path:
    """The bound database path; fails closed until server/backend/main.py binds one.

    Each handler calls this rather than taking the path as an injected
    parameter: the path is server configuration, and static analysis reads
    every handler parameter as request input.
    """
    if _database is None:
        raise HTTPException(status_code=503, detail="Track import storage is not configured")
    return _database()


_WRITE = [Depends(require_track_import_access)]


@router.get("")
def imported_track_list() -> list[dict[str, Any]]:
    return list_track_imports(track_import_db_path())


@router.post("", dependencies=_WRITE)
def imported_track_create(payload: dict[str, Any], response: Response) -> dict[str, Any]:
    """Parse and store one track file. 201 when new, 200 when the bytes were already stored."""
    db_path = track_import_db_path()
    filename = payload.get("source_filename")
    if not isinstance(filename, str) or not filename.strip():
        raise HTTPException(status_code=400, detail="source_filename is required")
    if track_file_format(filename) is None:
        raise HTTPException(status_code=400, detail="unsupported track file type; use .csv, .kml, .kmz or .gpx")
    encoded = payload.get("source_bytes_base64")
    if not isinstance(encoded, str) or not encoded:
        raise HTTPException(status_code=400, detail="source_bytes_base64 is required")
    # Reject obviously oversized base64 before allocating the decoded bytes.
    if len(encoded) > ((MAX_UPLOAD_BYTES + 2) // 3) * 4 + 4:
        raise HTTPException(status_code=413, detail="track file exceeds the import byte limit")
    try:
        source_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="invalid source_bytes_base64") from exc
    if len(source_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="track file exceeds the import byte limit")

    parsed = parse_track_file(source_bytes, filename)
    if not parsed.ready:
        raise HTTPException(
            status_code=422,
            detail={
                "status": parsed.status,
                "format": parsed.format,
                "manifestation": parsed.manifestation,
                "diagnostics": parsed.diagnostics,
                "message": f"track file was not stored: parse status {parsed.status}",
            },
        )
    try:
        result = persist_track_import(db_path, source_bytes=source_bytes, filename=filename, parsed=parsed)
    except TrackImportError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    response.status_code = 200 if result.duplicate else 201
    return {
        "import_id": result.import_id,
        "source_sha256": result.source_sha256,
        "track_count": result.track_count,
        "point_count": result.point_count,
        "candidate_count": result.candidate_count,
        "duplicate": result.duplicate,
        "status": parsed.status,
        "format": parsed.format,
        "manifestation": parsed.manifestation,
    }


@router.post("/bindings/refresh", dependencies=_WRITE)
def imported_track_refresh_candidates() -> dict[str, int]:
    """Recompute corpus candidates for every import (e.g. after a new corpus snapshot)."""
    try:
        return refresh_corpus_candidates(track_import_db_path())
    except TrackImportError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{import_id}.geojson")
def imported_track_geojson(import_id: int) -> JSONResponse:
    db_path = track_import_db_path()
    if read_track_import(db_path, import_id) is None:
        raise HTTPException(status_code=404, detail=f"no imported track file {import_id}")
    # The export is the accepted geometry in full: no map budget, no thinning.
    collection = import_feature_collection(db_path, import_id, max_points=None, max_track_points=None)
    return JSONResponse({**collection, "import_id": import_id}, media_type="application/geo+json")


@router.get("/{import_id}/source")
def imported_track_source(import_id: int) -> Response:
    source = read_source_bytes(track_import_db_path(), import_id)
    if source is None:
        raise HTTPException(status_code=404, detail=f"no imported track file {import_id}")
    return Response(
        content=source["bytes"],
        media_type=MEDIA_TYPES.get(source["format"], "application/octet-stream"),
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(source['filename'])}",
            "X-Content-SHA256": source["sha256"],
        },
    )


@router.get("/{import_id}")
def imported_track_detail(import_id: int) -> dict[str, Any]:
    detail = read_track_import(track_import_db_path(), import_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"no imported track file {import_id}")
    return detail
