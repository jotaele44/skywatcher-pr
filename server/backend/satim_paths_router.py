"""SATIM dirt-path tracer API.

  POST /api/satim/dirt-paths     multipart: ``file`` (an image), optional ``roi``
                                 ("x0,y0,x1,y1" in source pixels)

Analysis only: the uploaded image is decoded in memory, traced and discarded.
Nothing is stored. Because tracing is CPU-bound, the route sits behind the app's
write guard (local network or bearer token) and runs at most a few traces at once.
"""

from __future__ import annotations

import hashlib
import io
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from skywatcher.satim.paths import corridor_signals, trace_dirt_paths_in_image

router = APIRouter(tags=["satim"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
MAX_CONCURRENT_TRACES = 2
ACCEPTED_FORMATS = frozenset({"PNG", "JPEG", "WEBP", "TIFF", "HEIF", "MPO"})

_slots = threading.BoundedSemaphore(MAX_CONCURRENT_TRACES)

try:  # HEIC screenshots from iPhones; optional on Windows.
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover - platform dependent
    pass


def require_trace_access() -> None:
    """Placeholder guard; fails closed until server/backend/main.py overrides it.

    main.py binds this to its write guard through ``app.dependency_overrides``, so
    this module never imports main (no import cycle).
    """
    raise HTTPException(status_code=503, detail="Tracer access is not configured")


def parse_roi(text: str | None) -> tuple[int, int, int, int] | None:
    if text is None or not text.strip():
        return None
    try:
        parts = [int(round(float(value))) for value in text.split(",")]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="roi must be four numbers: x0,y0,x1,y1") from exc
    if len(parts) != 4:
        raise HTTPException(status_code=422, detail="roi must be four numbers: x0,y0,x1,y1")
    x0, y0, x1, y1 = parts
    if min(parts) < 0 or x1 <= x0 or y1 <= y0:
        raise HTTPException(status_code=422, detail="roi must satisfy 0 <= x0 < x1 and 0 <= y0 < y1")
    return x0, y0, x1, y1


def _decode(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=415, detail="The file is not an image this tracer can read") from exc
    if image.format not in ACCEPTED_FORMATS:
        raise HTTPException(status_code=415, detail=f"Unsupported image format: {image.format}")
    width, height = image.size
    if width * height > MAX_IMAGE_PIXELS:
        raise HTTPException(status_code=413, detail="Image is larger than 40 megapixels")
    try:
        image.load()
    except (OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=415, detail="The image could not be decoded") from exc
    return image


def trace_payload(data: bytes, filename: str, roi: tuple[int, int, int, int] | None) -> dict[str, Any]:
    """Trace ``data`` and return the API payload. Pure; used by the route and tests."""
    image = _decode(data)
    try:
        result = trace_dirt_paths_in_image(
            image,
            roi=roi,
            source_sha256=hashlib.sha256(data).hexdigest(),
            source_path=filename,
        )
    except ValueError as exc:  # roi outside the image
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        image.close()
    payload = result.to_dict()
    for path, record in zip(result.paths, payload["paths"], strict=True):
        record["corridor_signals"] = corridor_signals(path, result)
    return payload


@router.post("/api/satim/dirt-paths", dependencies=[Depends(require_trace_access)])
async def satim_dirt_paths(request: Request) -> dict[str, Any]:
    """Trace dirt-path candidates in an uploaded image. Stores nothing."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES + 1024 * 1024:
        raise HTTPException(status_code=413, detail="Upload is larger than the 25 MB limit")
    try:
        form = await request.form(max_files=1, max_fields=4)
    except Exception as exc:  # malformed multipart bodies
        raise HTTPException(status_code=400, detail="Send the image as multipart/form-data") from exc
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise HTTPException(status_code=422, detail="Attach an image in the 'file' field")
        roi_field = form.get("roi")
        roi = parse_roi(roi_field if isinstance(roi_field, str) else None)
        data = await upload.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Upload is larger than the 25 MB limit")
        if not data:
            raise HTTPException(status_code=422, detail="The uploaded file is empty")
        filename = (upload.filename or "upload")[:200]
    finally:
        await form.close()

    if not _slots.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="The tracer is busy; try again in a few seconds")
    try:
        return await run_in_threadpool(trace_payload, data, filename, roi)
    finally:
        _slots.release()
