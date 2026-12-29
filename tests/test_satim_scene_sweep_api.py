import io
import json
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fr24.rlsm_playhead import read_screen_state
from server.backend import satim_scene_sweep_router as router_module
from server.backend import scene_sweep_executor as executor
from skywatcher.satim.scene_sweep import build_request
from tests.scene_sweep_fixtures import PANEL_TEXT, TANKS, frame, in_view, raw

URL = "/api/satim/scene-sweep"


@pytest.fixture(scope="module")
def png():
    buffer = io.BytesIO()
    frame().save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def client(monkeypatch):
    for name in ("SKYWATCHER_SCENE_SWEEP_ENABLED", "SKYWATCHER_SCENE_SWEEP_MODEL", "ANTHROPIC_API_KEY", "AGUAYLUZ_UTILITY_ASSETS"):
        monkeypatch.delenv(name, raising=False)
    app = FastAPI()
    app.include_router(router_module.router)
    app.dependency_overrides[router_module.require_sweep_access] = lambda: None
    return TestClient(app)


class FakeClient:
    """Stands in for the SDK client: records requests, returns canned text."""

    def __init__(self, *texts, stop_reason="end_turn", error=None):
        self.texts, self.stop_reason, self.error, self.calls = list(texts), stop_reason, error, []
        self.messages = self

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def get_final_message(self):
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=self.texts.pop(0))],
            usage=SimpleNamespace(input_tokens=100, output_tokens=10),
        )


def answer():
    image = frame()
    view = build_request(image, read_screen_state(image)).views[0]
    return json.dumps({"features": [raw(in_view(view, box)) for box in TANKS]})


def test_without_a_model_it_says_so_and_calls_nothing(client, png):
    status = client.get(f"{URL}/status").json()
    assert status["model"]["available"] is False and "ANTHROPIC_API_KEY" in status["model"]["missing"]
    response = client.post(URL, files={"file": ("a.png", png)})
    assert response.status_code == 409 and "No vision model" in response.json()["detail"]


def test_live_run_then_replay_gives_the_same_report(client, png, monkeypatch):
    fake = FakeClient(answer(), PANEL_TEXT)
    monkeypatch.setenv("SKYWATCHER_SCENE_SWEEP_MODEL", "test-model")
    real_run = executor.run
    monkeypatch.setattr(executor, "run", lambda *args: real_run(*args, client_factory=lambda: fake))
    live = client.post(URL, files={"file": ("private name.png", png)})
    assert live.status_code == 200, live.text
    body = live.json()
    assert body["report"]["runner"]["usage"]["input_tokens"] == 200
    assert body["report"]["runner"]["production"] is False
    assert body["report"]["panel"]["status"] == "PANEL_NOT_AT_VIEWPORT"
    assert "private name" not in live.text

    def fail(*_):
        raise AssertionError("a replay must not call the model")

    monkeypatch.setattr(executor, "run", fail)
    again = client.post(URL, files={"file": ("a.png", png), "result": ("r.json", json.dumps(body["saved_result"]))})
    assert again.json()["replayed"] is True and again.json()["report"] == body["report"]


def test_control_points_position_a_replay_and_are_not_kept(client, png, monkeypatch, tmp_path):
    (tmp_path / "hydro").mkdir()
    # 1 px = 1 m around the first synthetic tank, whose centre is (370, 770).
    lat, lon, metre = 18.123456, -66.123456, 1 / 111_320
    (tmp_path / "hydro" / "features_tank.jsonl").write_text(
        json.dumps({"feature_id": "TANK:TEST", "feature_type": "tank", "lat": lat, "lon": lon})
    )
    (tmp_path / "utility_assets.jsonl").write_text("")
    monkeypatch.setenv("AGUAYLUZ_UTILITY_ASSETS", str(tmp_path / "utility_assets.jsonl"))
    calls = []
    fake = FakeClient(answer(), PANEL_TEXT)
    monkeypatch.setenv("SKYWATCHER_SCENE_SWEEP_MODEL", "test-model")
    real_run = executor.run
    monkeypatch.setattr(executor, "run", lambda *args: calls.append(1) or real_run(*args, client_factory=lambda: fake))

    def post(points, **files):
        return client.post(URL, files={"file": ("a.png", png), **files}, data={"control_points": json.dumps(points)})

    good = [
        {"x": 370, "y": 770, "lat": lat, "lon": lon},
        {"x": 970, "y": 370, "lat": lat + 400 * metre, "lon": lon + 600 * metre / 0.9504},
    ]
    refused = post([good[0], {**good[1], "lat": 99}])
    assert refused.status_code == 422 and "Puerto Rico" in refused.json()["detail"]
    assert calls == []  # a bad position costs nothing

    plain = client.post(URL, files={"file": ("a.png", png)}).json()
    assert {f["infrastructure"]["status"] for f in plain["report"]["features"]} == {"UNLOCATED"}
    saved = {"result": ("r.json", json.dumps(plain["saved_result"]))}
    placed = post(good, **saved)
    body = placed.json()
    assert placed.status_code == 200 and calls == [1] and body["replayed"] is True
    assert body["report"]["features"][0]["infrastructure"]["distance_m"] < 5
    assert body["saved_result"] == plain["saved_result"]
    assert "18.123" not in placed.text and "66.123" not in placed.text
    assert "TANK:TEST" not in json.dumps([body["export"], body["saved_result"]])
    assert client.post(URL, files={"file": ("a.png", png)}, data={"control_points": "1" * 1001}).status_code == 422


def test_the_request_holds_only_the_prompt_and_images(monkeypatch):
    monkeypatch.setenv("SKYWATCHER_SCENE_SWEEP_MODEL", "test-model")
    image = frame()
    state = read_screen_state(image)
    fake = FakeClient(answer(), PANEL_TEXT)
    executor.run(build_request(image, state), image, state, client_factory=lambda: fake)
    sweep, panel = fake.calls
    assert sweep["model"] == "test-model"
    texts = [block["text"] for block in sweep["messages"][0]["content"] if block["type"] == "text"]
    assert all(text.startswith("View ") for text in texts)
    assert sweep["output_config"]["format"]["type"] == "json_schema"
    assert len(panel["messages"][0]["content"]) == 1


@pytest.mark.parametrize(
    ("fake", "status"),
    [
        (FakeClient("{}", stop_reason="refusal"), 502),
        (FakeClient('{"features": [', stop_reason="max_tokens"), 502),
        (FakeClient("not json"), 502),
        (FakeClient(error=type("E", (Exception,), {"status_code": 401})("sk-secret")), 502),
        (FakeClient(error=type("E", (Exception,), {"status_code": 429})("slow")), 503),
    ],
)
def test_model_failures_are_reported_without_provider_text(fake, status):
    image = frame(panel=False)
    state = read_screen_state(image)
    with pytest.raises(executor.ExecutorError) as caught:
        executor.run(build_request(image, state), image, state, client_factory=lambda: fake)
    assert caught.value.status == status and "sk-secret" not in str(caught.value)


@pytest.mark.parametrize(
    ("files", "data", "status"),
    [
        ({}, {}, 422),
        ({"file": ("a.png", b"")}, {}, 422),
        ({"file": ("a.png", b"not an image")}, {}, 415),
    ],
)
def test_bad_uploads(client, files, data, status):
    files = files or {"other": ("a.txt", b"x")}
    assert client.post(URL, files=files, data=data).status_code == status


def test_bad_saved_results_and_registration(client, png):
    for text in ("{", "{}", json.dumps({"schema_version": "x", "frames": []})):
        response = client.post(URL, files={"file": ("a.png", png), "result": ("r.json", text)})
        assert response.status_code == 422, text
    response = client.post(URL, files={"file": ("a.png", png)}, data={"registration": "N1; DROP"})
    assert response.status_code == 422


def test_the_route_fails_closed_without_the_app_guard(png):
    app = FastAPI()
    app.include_router(router_module.router)
    assert TestClient(app).post(URL, files={"file": ("a.png", png)}).status_code == 503


def test_the_desktop_bundle_ships_what_a_sweep_reads(monkeypatch, tmp_path):
    from skywatcher.core.resource_root import resource_root
    from skywatcher.corrim.scene_context import HISTORY_CSV
    from skywatcher.satim.capabilities import CATALOG_PATH
    from skywatcher.satim.scene_sweep.contract import SCHEMA_PATH

    root = resource_root()
    spec = (root / "desktop" / "pyinstaller.spec").read_text(encoding="utf-8")
    for path in (CATALOG_PATH, SCHEMA_PATH):
        assert path.is_file() and path.relative_to(root).as_posix() in spec
    assert HISTORY_CSV.relative_to(root).parts[0] == "reports"  # bundled whole
    monkeypatch.setattr("sys._MEIPASS", str(tmp_path), raising=False)
    assert resource_root() == tmp_path


def test_main_app_binds_the_write_guard():
    from server.backend.main import app, require_write_access

    assert app.dependency_overrides[router_module.require_sweep_access] is require_write_access
