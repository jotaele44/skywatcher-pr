"""gis-layer-catalog/1.0 built from configs/gis_layer_catalog.json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from skywatcher.gis_catalog import GisCatalogError, build_gis_catalog

jsonschema = pytest.importorskip("jsonschema")

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "schemas"


def _schema(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def config() -> dict:
    return json.loads((ROOT / "configs" / "gis_layer_catalog.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "name",
    ["gis_layer_catalog_v1.schema.json", "gis_query_v1.schema.json", "gis_scenario_result_v1.schema.json"],
)
def test_mirrored_gis_schemas_are_valid_draft_2020_12(name):
    jsonschema.Draft202012Validator.check_schema(_schema(name))


def test_catalog_validates_against_the_mirrored_contract(config):
    document = build_gis_catalog(config, data_available=lambda _layer: True)
    jsonschema.validate(document, _schema("gis_layer_catalog_v1.schema.json"))
    assert document["producer_repo"] == "skywatcher-pr"


def test_n400ah_tracks_are_blocked_without_geometry_or_export(config):
    by_id = {layer["layer_id"]: layer for layer in build_gis_catalog(config)["layers"]}
    layer = by_id["n400ah_tracks"]
    assert layer["status"] == "blocked"
    assert layer["source"]["kind"] == "none"
    assert layer["exportable"] is False
    assert "receipts" in layer["blocked_reason"]


def test_only_public_layers_are_exportable(config):
    by_id = {layer["layer_id"]: layer for layer in build_gis_catalog(config)["layers"]}
    assert by_id["airports"]["exportable"] is True
    for restricted in ("adsb_tracks", "rlsm_aircraft_positions", "aircraft_relations"):
        assert by_id[restricted]["access_default"] == "RESTRICTED"
        assert by_id[restricted]["exportable"] is False


def test_zoom_thresholds_stay_unset_until_measured(config):
    assert all(
        layer["min_zoom"] is None and layer["max_zoom"] is None
        for layer in build_gis_catalog(config)["layers"]
    )


def test_duplicate_layer_ids_are_rejected():
    with pytest.raises(GisCatalogError):
        build_gis_catalog({"layers": [{"layer_id": "a"}, {"layer_id": "a"}]})
