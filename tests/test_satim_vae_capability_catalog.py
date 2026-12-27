"""SATIM VAE capability catalog: schema, consistency, crosswalk coverage and rendered doc."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from satim_cut_fill import CutFillClass  # noqa: E402
from satim_linear_corridor import CorridorClass  # noqa: E402
from satim_patchwork import PatchworkClass  # noqa: E402
from satim_road_end import RoadEndClass  # noqa: E402
from satim_temporal_change import ChangeType  # noqa: E402
from satim_water_feature import WaterClass  # noqa: E402
from skywatcher.satim import capabilities  # noqa: E402
from skywatcher.satim.landscape.classifier import NEGATIVE_CONTROL_CLASSES  # noqa: E402
from skywatcher.satim.paths.tracer import CANDIDATE_CLASS  # noqa: E402


@pytest.fixture(scope="module")
def catalog() -> dict:
    return capabilities.load_catalog()


def test_catalog_matches_schema(catalog: dict) -> None:
    schema = json.loads(capabilities.SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(catalog)


def test_catalog_is_internally_consistent(catalog: dict) -> None:
    assert capabilities.validate_catalog(catalog) == []


def test_validator_reports_broken_references(catalog: dict) -> None:
    broken = json.loads(json.dumps(catalog))
    first = broken["elements"][0]
    first["depends_on"] = ["VAE-ZZZ-999"]
    first["implementations"] = ["does/not/exist.py"]
    broken["elements"].append(dict(broken["elements"][1]))
    problems = capabilities.validate_catalog(broken)
    assert any("unknown dependency VAE-ZZZ-999" in p for p in problems)
    assert any("implementation path missing" in p for p in problems)
    assert any("duplicate element id" in p for p in problems)


def test_implemented_status_is_honest(catalog: dict) -> None:
    for element in catalog["elements"]:
        if element["status"] in ("DECLARED_IN_SPEC", "PROPOSED"):
            assert element["implementations"] == [], element["id"]


def test_every_existing_satim_class_is_catalogued(catalog: dict) -> None:
    keys = capabilities.crosswalk_keys(catalog)
    expected = {f"landscape:{name}" for name in ("AGRICULTURAL_MOSAIC", *NEGATIVE_CONTROL_CLASSES)}
    for enum in (WaterClass, RoadEndClass, CutFillClass, PatchworkClass, CorridorClass, ChangeType):
        expected |= {f"{enum.__module__}.{enum.__name__}:{member.value}" for member in enum}
    artifacts = json.loads(
        (ROOT / "src/skywatcher/satim/artifacts/artifact_taxonomy_v1.json").read_text(
            encoding="utf-8"
        )
    )
    expected |= {f"artifact_taxonomy_v1:{cls['id']}" for cls in artifacts["classes"]}
    assert sorted(expected - keys) == []
    dirt = [e for e in catalog["elements"] if CANDIDATE_CLASS in e["terminal_states"]]
    assert [e["id"] for e in dirt] == ["VAE-LIN-001"]


def test_every_spec_module_is_catalogued(catalog: dict) -> None:
    keys = capabilities.crosswalk_keys(catalog)
    # Module 21 (domain-specific downstream analysis) belongs to consumers, not the VAE.
    missing = [n for n in range(1, 21) if f"spec_v0_2.module:{n}" not in keys]
    assert missing == []


def test_rendered_doc_is_current(catalog: dict) -> None:
    rendered = capabilities.render_markdown(catalog)
    on_disk = capabilities.MARKDOWN_PATH.read_text(encoding="utf-8")
    assert on_disk == rendered, (
        "docs/SATIM_VAE_CAPABILITY_CATALOG.md is stale; regenerate it with "
        "skywatcher.satim.capabilities.write_markdown()"
    )
