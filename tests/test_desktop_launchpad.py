"""Skywatcher's Launch Pad declaration (desktop/config.py).

The screen itself lives in the shared prii_desktop runtime; these tests keep the
declaration true to this repository. They skip when the installed runtime
predates the Launch Pad.
"""

import re
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

launchpad = pytest.importorskip("prii_desktop.launchpad")

from prii_desktop import DesktopConfig  # noqa: E402

from desktop import config  # noqa: E402

ROOT = Path(config.REPO_ROOT)


def _spec():
    return launchpad.launchpad_spec(DesktopConfig.from_module(config))


def test_declaration_is_valid_two_mode():
    spec = _spec()
    assert spec is not None and spec.has_modes
    # Operator relies on the backend's loopback rule, so it sets no credential.
    assert spec.operator.token_env is None


def test_start_pages_are_real_routes():
    routes = (ROOT / "frontend/src/App.jsx").read_text()
    for page in _spec().start_pages:
        assert f'path="{page.route}"' in routes, page.route


BACKEND = ROOT / "server" / "backend"

# Every non-GET route the backend serves, with its router prefix applied.
READS = [
    ("POST", "/api/query"),
    ("POST", "/api/entities/{entity_name}/filter"),
    ("POST", "/api/gis/query"),
    ("POST", "/api/gis/export"),
    ("POST", "/api/gis/tracks/aoi"),
    ("POST", "/api/gis/scenario"),
    ("POST", "/api/console/live/routes"),
    ("POST", "/api/satim/dirt-paths"),
]
WRITES = [
    ("POST", "/api/flight-corpus/archive/snapshots"),
    ("POST", "/api/entities/{entity_name}"),
    ("PATCH", "/api/entities/{entity_name}/{entity_id}"),
    ("POST", "/api/sky-cameras/submissions"),
    ("POST", "/api/sky-cameras/submissions/{submission_id}/decision"),
    ("POST", "/api/screenshot-runs"),
    ("POST", "/api/screenshot-runs/certification/audit"),
    ("POST", "/api/screenshot-runs/{job_id}/control"),
    ("POST", "/api/screenshot-runs/{job_id}/review"),
    ("POST", "/api/tracks/imported"),
    ("POST", "/api/tracks/imported/bindings/refresh"),
    ("POST", "/api/console/live/recorder/start"),
    ("POST", "/api/console/live/recorder/stop"),
    ("POST", "/api/ocean/history/imports"),
    ("POST", "/api/ocean/history/imports/cancel"),
    ("DELETE", "/api/ocean/history/days/{day}"),
    # Stores nothing, but can call a paid model, so Guest may not use it.
    ("POST", "/api/satim/scene-sweep"),
]


def test_every_non_get_route_is_classified():
    """A new non-GET route anywhere in server/backend fails here until classified.

    A read-only one (search, filter, query, export download) also needs an allow
    entry in LAUNCHPAD["guest_guard"]; a write only needs adding to WRITES.
    """
    sources = "\n".join(
        path.read_text() for path in sorted(BACKEND.rglob("*.py")) if "tests" not in path.parts
    )
    declared = re.findall(r"@\w+\.(post|put|patch|delete|api_route)\(", sources)
    assert sorted(declared) == sorted(m.lower() for m, _ in READS + WRITES), declared
    assert "add_api_route(" not in sources


def test_guest_allow_list_is_exactly_the_read_only_posts():
    assert _spec().guest_allow == (
        "POST /api/entities/*/filter",
        "POST /api/query",
        "POST /api/gis/query",
        "POST /api/gis/export",
        "POST /api/gis/tracks/aoi",
        "POST /api/gis/scenario",
        "POST /api/console/live/routes",
        "POST /api/satim/dirt-paths",
    )


def test_the_guest_guard_lets_reads_through_and_refuses_writes(monkeypatch):
    guard = launchpad.GuestGuard(None, _spec().guest_allow)
    monkeypatch.setenv(launchpad.ACCESS_MODE_ENV, "guest")
    for method, path in READS:
        assert guard.allowed(method, re.sub(r"\{[^}]+\}", "x", path)), path
    for method, path in WRITES:
        assert not guard.allowed(method, re.sub(r"\{[^}]+\}", "x", path)), path


def test_options_bind_variables_the_backend_reads():
    code = "\n".join(
        path.read_text()
        for path in (
            ROOT / "server/backend/cameras_router.py",
            ROOT / "src/skywatcher/query/llm.py",
            ROOT / "adsb/config.py",
        )
    )
    for option in _spec().options:
        assert f'"{option.env}"' in code, option.env


def test_status_counts_archive_and_pending_submissions(tmp_path, monkeypatch):
    archive = tmp_path / "skywatcher.db"
    conn = sqlite3.connect(archive)
    conn.execute("CREATE TABLE flight_corpus_snapshots (id TEXT)")
    conn.executemany("INSERT INTO flight_corpus_snapshots VALUES (?)", [("a",), ("b",)])
    conn.commit()
    conn.close()
    cameras = tmp_path / "cameras"
    cameras.mkdir()
    conn = sqlite3.connect(cameras / "submissions.sqlite")
    conn.execute("CREATE TABLE submissions (id TEXT, status TEXT)")
    conn.executemany(
        "INSERT INTO submissions VALUES (?, ?)", [("1", "pending"), ("2", "approved")]
    )
    conn.commit()
    conn.close()
    monkeypatch.setenv("SKYWATCHER_DB", str(archive))
    monkeypatch.setenv("SKYWATCHER_SKY_CAMERAS_ROOT", str(cameras))

    rows = {row["label"]: row for row in config._launchpad_status()}

    assert rows["Reference data"]["status"] == "pass"
    assert rows["Flight archive"]["value"] == "2 snapshots"
    assert rows["Sky camera submissions"]["value"] == "1 pending"
    assert rows["Sky camera submissions"]["status"] == "warn"


def test_status_creates_nothing_when_stores_are_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYWATCHER_DB", str(tmp_path / "none.db"))
    monkeypatch.setenv("SKYWATCHER_SKY_CAMERAS_ROOT", str(tmp_path / "none"))
    rows = {row["label"]: row for row in config._launchpad_status()}
    assert rows["Flight archive"]["value"] == "Empty"
    assert rows["Sky camera submissions"]["value"] == "None"
    assert list(tmp_path.iterdir()) == []
