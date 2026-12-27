"""POST /api/satim/dirt-paths: guarded, store-nothing dirt-path tracing."""

from __future__ import annotations

import io
import json
import random
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import server.backend.main as backend
from server.backend import satim_paths_router

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas/satim_dirt_path_trace_v0_1.schema.json").read_text(encoding="utf-8"))


def _scene(fmt: str = "PNG") -> bytes:
    rng = random.Random(4)
    image = Image.new("RGB", (240, 360), (40, 62, 38))
    draw = ImageDraw.Draw(image)
    for _ in range(1200):
        x, y, r, s = rng.randrange(240), rng.randrange(360), rng.randint(3, 8), rng.randint(-12, 20)
        draw.ellipse([x - r, y - r, x + r, y + r], fill=(40 + s, 68 + s, 38 + s // 2))
    draw.line([(120, 15), (110, 180), (150, 345)], fill=(150, 124, 98), width=6, joint="curve")
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(backend, "_WRITE_TOKEN", "test-token")
    return TestClient(backend.app, headers={"Authorization": "Bearer test-token"})


def _post(client, data: bytes, roi: str | None = None, name: str = "scene.png", **kwargs):
    form = {"roi": roi} if roi is not None else {}
    return client.post(
        "/api/satim/dirt-paths", files={"file": (name, data, "image/png")}, data=form, **kwargs
    )


def test_traces_upload_and_conforms_to_schema(client):
    response = _post(client, _scene())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["terminal_state"] == "DIRT_PATH_CANDIDATES_TRACED"
    assert body["source"]["path"] == "scene.png"
    first = body["paths"][0]
    assert first["corridor_signals"]["UNPAVED_LINEAR_CLEARING"] == first["confidence"]
    stripped = dict(body, paths=[{k: v for k, v in p.items() if k != "corridor_signals"} for p in body["paths"]])
    jsonschema.validate(stripped, SCHEMA)


def test_jpeg_and_roi_are_accepted(client):
    body = _post(client, _scene("JPEG"), roi="0,180,240,360", name="scene.jpg").json()
    assert body["roi_px"] == [0, 180, 240, 360]
    assert all(point[1] >= 179 for path in body["paths"] for point in path["polyline_px"])


def test_requires_write_access(client):
    response = _post(client, _scene(), headers={"Authorization": "Bearer wrong"})
    assert response.status_code == 401


@pytest.mark.parametrize(
    ("roi", "status"),
    [("1,2,3", 422), ("a,b,c,d", 422), ("10,10,5,20", 422), ("5000,5000,6000,6000", 422)],
)
def test_bad_roi_is_rejected(client, roi, status):
    assert _post(client, _scene(), roi=roi).status_code == status


def test_non_image_and_missing_file_are_rejected(client):
    assert _post(client, b"not an image at all").status_code == 415
    assert client.post("/api/satim/dirt-paths", data={"roi": "0,0,1,1"}).status_code == 422


def test_oversized_images_are_refused(client, monkeypatch):
    monkeypatch.setattr(satim_paths_router, "MAX_IMAGE_PIXELS", 1000)
    assert _post(client, _scene()).status_code == 413
    monkeypatch.setattr(satim_paths_router, "MAX_UPLOAD_BYTES", 100)
    assert _post(client, _scene()).status_code == 413


def test_busy_tracer_answers_429(client, monkeypatch):
    class Busy:
        def acquire(self, blocking=True):
            return False

        def release(self):  # pragma: no cover - never acquired
            raise AssertionError

    monkeypatch.setattr(satim_paths_router, "_slots", Busy())
    assert _post(client, _scene()).status_code == 429


def test_router_without_override_fails_closed():
    from fastapi import FastAPI

    bare = FastAPI()
    bare.include_router(satim_paths_router.router)
    assert _post(TestClient(bare), _scene()).status_code == 503
