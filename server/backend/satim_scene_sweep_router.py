"""SATIM scene sweep API.

  GET  /api/satim/scene-sweep/status   whether a vision model is configured
  POST /api/satim/scene-sweep          multipart: ``file`` (an image), optional
                                       ``result`` (a saved sweep result, JSON),
                                       optional ``registration`` and optional
                                       ``control_points`` (two points, JSON)

One image per request, so a client can show progress and retry a single failure. With
``result`` no model is called. Without it the image's map area and panel are sent to the
configured model provider; control points never are. Nothing is stored here. The route sits behind the app's write
guard because a live sweep costs money.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from PIL import ImageOps
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from fr24.rlsm_playhead import read_screen_state
from server.backend import scene_sweep_executor as executor
from server.backend.satim_paths_router import MAX_UPLOAD_BYTES, _decode
from skywatcher.corrim.map_position import MapPositionError, position_from_points
from skywatcher.corrim.scene_context import redact_for_export, sweep_context
from skywatcher.satim.scene_sweep import (
    PROMPT_VERSION,
    TILING_VERSION,
    SweepResultError,
    build_request,
    saved_result,
    select_frame,
)

router = APIRouter(tags=["satim"])

MAX_RESULT_BYTES = 4 * 1024 * 1024
MAX_CONTROL_POINTS_CHARS = 1000
MAX_CONCURRENT_SWEEPS = 2
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_SWEEPS)


def require_sweep_access() -> None:
    """Placeholder guard; fails closed until server/backend/main.py overrides it."""
    raise HTTPException(status_code=503, detail="Scene sweep access is not configured")


def _assets_path() -> Path | None:
    value = os.environ.get("AGUAYLUZ_UTILITY_ASSETS", "").strip()
    return Path(value) if value else None


def sweep_payload(
    data: bytes, result: bytes | None, registration: str | None, control_points: str | None = None
) -> dict[str, Any]:
    """Sweep one image, or replay a saved result for it."""
    sha256 = hashlib.sha256(data).hexdigest()
    frame = None
    if result is not None:
        try:
            frame = select_frame(json.loads(result), sha256, TILING_VERSION)
        except SweepResultError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="The saved result is not valid JSON.") from exc
    decoded = _decode(data)
    try:
        image = ImageOps.exif_transpose(decoded).convert("RGB")
    finally:
        decoded.close()
    try:
        state = read_screen_state(image)
        # Before the model call: a mistyped coordinate must not cost money.
        position = position_from_points(control_points, state.viewport) if control_points else None
        if frame is not None:
            answer, panel_text, runner = frame["answer"], frame["panel_text"], frame["runner"]
            prompt_version, replayed = frame["prompt_version"], True
        else:
            answer, panel_text, runner = executor.run(build_request(image, state), image, state)
            prompt_version, replayed = PROMPT_VERSION, False
        report = sweep_context(
            image,
            source_sha256=sha256,
            answer=answer,
            runner=runner,
            panel_text=panel_text,
            registration=registration,
            assets_path=_assets_path(),
            position=position,
            state=state,
            prompt_version=prompt_version,
        )
    except (SweepResultError, MapPositionError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except executor.ExecutorError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    return {
        "replayed": replayed,
        "report": report,
        "export": redact_for_export(report),
        # Raw answer for a later replay. Local use only: it is not redacted.
        "saved_result": saved_result(
            source_sha256=sha256,
            prompt_version=prompt_version,
            tiling_version=TILING_VERSION,
            runner=runner,
            answer=answer,
            panel_text=panel_text,
        ),
    }


@router.get("/api/satim/scene-sweep/status")
def scene_sweep_status() -> dict[str, Any]:
    return {
        "model": executor.status(),
        "utility_records_configured": bool((path := _assets_path()) and path.is_file()),
        "prompt_version": PROMPT_VERSION,
        "tiling_version": TILING_VERSION,
    }


@router.post("/api/satim/scene-sweep", dependencies=[Depends(require_sweep_access)])
async def satim_scene_sweep(request: Request) -> dict[str, Any]:
    """Find notable ground features in one image without being told what to look for."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES + MAX_RESULT_BYTES + 1024 * 1024:
        raise HTTPException(status_code=413, detail="Upload is larger than the 25 MB limit")
    try:
        form = await request.form(max_files=2, max_fields=4)
    except Exception as exc:  # malformed multipart bodies
        raise HTTPException(status_code=400, detail="Send the image as multipart/form-data") from exc
    try:
        upload, saved, reg = form.get("file"), form.get("result"), form.get("registration")
        if not isinstance(upload, UploadFile):
            raise HTTPException(status_code=422, detail="Attach an image in the 'file' field")
        data = await upload.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Upload is larger than the 25 MB limit")
        if not data:
            raise HTTPException(status_code=422, detail="The uploaded file is empty")
        result = None
        if saved is not None:
            if not isinstance(saved, UploadFile):
                raise HTTPException(status_code=422, detail="Attach the saved result as a JSON file")
            result = await saved.read(MAX_RESULT_BYTES + 1)
            if len(result) > MAX_RESULT_BYTES:
                raise HTTPException(status_code=413, detail="The saved result is larger than 4 MB")
        registration = reg.strip().upper() if isinstance(reg, str) and reg.strip() else None
        if registration and not re.fullmatch(r"[A-Z0-9-]{2,10}", registration):
            raise HTTPException(status_code=422, detail="registration must be 2-10 letters, digits or hyphens")
        raw_points = form.get("control_points")
        control_points = raw_points.strip() if isinstance(raw_points, str) and raw_points.strip() else None
        if control_points and len(control_points) > MAX_CONTROL_POINTS_CHARS:
            raise HTTPException(status_code=422, detail="Send two points, each with x, y, lat and lon.")
    finally:
        await form.close()

    if not _slots.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Two sweeps are already running; try again shortly")
    try:
        return await run_in_threadpool(sweep_payload, data, result, registration, control_points)
    finally:
        _slots.release()
