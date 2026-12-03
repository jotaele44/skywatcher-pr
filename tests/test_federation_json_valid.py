"""Every JSON file under .federation/ must parse.

A merge that splices two capability entries together leaves the manifest
unreadable, and every tool that reads it then fails for an unrelated change.
This runs in the ordinary test job so the damage is caught where it lands.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

FEDERATION_DIR = Path(__file__).resolve().parents[1] / ".federation"
JSON_FILES = sorted(FEDERATION_DIR.rglob("*.json"))


def test_federation_directory_has_json_files() -> None:
    assert JSON_FILES, f"no JSON files found under {FEDERATION_DIR}"


@pytest.mark.parametrize("path", JSON_FILES, ids=lambda p: p.relative_to(FEDERATION_DIR).as_posix())
def test_federation_json_parses(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        pytest.fail(f"{path.name} is not valid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}")


def test_capability_ids_are_unique() -> None:
    manifest = FEDERATION_DIR / "gui-capabilities.json"
    if not manifest.exists():
        pytest.skip("this repository has no capability manifest")
    ids = [entry["id"] for entry in json.loads(manifest.read_text(encoding="utf-8"))["capabilities"]]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    assert not duplicates, f"duplicate capability ids: {duplicates}"
