"""Imagery ecosystem registry: schema, coverage, boundary agreement, workflows, rendered doc."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from skywatcher.core import imagery_ecosystem as eco
from skywatcher.satim import capabilities

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def registry() -> dict:
    return eco.load_registry()


def test_registry_matches_schema(registry: dict) -> None:
    schema = json.loads(eco.SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(registry)


def test_registry_is_consistent_with_the_repository(registry: dict) -> None:
    assert eco.validate_registry(registry) == []


def test_every_imagery_file_has_exactly_one_component(registry: dict) -> None:
    owners = eco.file_owners(registry)
    assert sorted(eco.discovered_files(registry) - set(owners)) == []
    assert {f: ids for f, ids in owners.items() if len(ids) > 1} == {}


def test_every_fr24_module_is_in_a_boundary_bucket() -> None:
    buckets = eco.boundary_buckets()
    unclassified = sorted(
        p.relative_to(ROOT).as_posix()
        for p in (ROOT / "fr24").glob("*.py")
        if p.name != "__init__.py" and p.relative_to(ROOT).as_posix() not in buckets
    )
    assert unclassified == []


def test_validator_reports_drift(registry: dict, tmp_path: Path) -> None:
    broken = json.loads(json.dumps(registry))
    rlsm = next(c for c in broken["components"] if c["id"] == "ECO-RLSM-06")
    rlsm["grouping"] = "SATIM"  # disagrees with module_boundaries ("rlsm")
    broken["components"].remove(next(c for c in broken["components"] if c["id"] == "ECO-RLSM-05"))
    broken["workflows"][0]["steps"][0]["components"].append("ECO-NOPE-99")
    problems = eco.validate_registry(broken)
    assert any("fr24/rlsm_aircraft_markers.py" in p and "'rlsm'" in p for p in problems)
    assert any("fr24/rlsm_icons.py: imagery file not covered" in p for p in problems)
    assert any("unknown component ECO-NOPE-99" in p for p in problems)


def test_gui_capabilities_exist(registry: dict) -> None:
    manifest = json.loads((ROOT / ".federation/gui-capabilities.json").read_text(encoding="utf-8"))
    caps = manifest["capabilities"] if isinstance(manifest, dict) else manifest
    known = {cap["id"] for cap in caps}
    referenced = {cap for w in registry["workflows"] for cap in w["gui_capabilities"]}
    assert sorted(referenced - known) == []


def test_vae_elements_resolve_and_implementations_are_owned_consistently(registry: dict) -> None:
    catalog = capabilities.load_catalog()
    elements = capabilities.elements_by_id(catalog)
    referenced = {v for c in registry["components"] for v in c["vae_elements"]}
    assert sorted(referenced - set(elements)) == []

    owners = eco.file_owners(registry)
    groupings = {c["id"]: c["grouping"] for c in registry["components"]}
    mismatched = []
    for element in catalog["elements"]:
        for path in element["implementations"]:
            ids = owners.get(path)
            assert ids, f"{element['id']}: {path} is not in the ecosystem registry"
            grouping = groupings[ids[0]]
            if element["status"] == "UPSTREAM_EXTRACTION":
                if grouping != element["owner"]:
                    mismatched.append(
                        f"{element['id']}: {path} is {grouping}, element owner {element['owner']}"
                    )
            elif grouping != "SATIM":
                mismatched.append(f"{element['id']}: SATIM implementation {path} is {grouping}")
    assert mismatched == []


def test_rendered_doc_is_current(registry: dict) -> None:
    assert eco.MARKDOWN_PATH.read_text(encoding="utf-8") == eco.render_markdown(registry), (
        "docs/IMAGERY_ECOSYSTEM.md is stale; regenerate it with "
        "skywatcher.core.imagery_ecosystem.write_markdown()"
    )
