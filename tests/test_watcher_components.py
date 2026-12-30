import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from skywatcher.core.components import COMPONENTS, WatcherComponent, get_component
from skywatcher.core.domain_registry import validate_domain_path
from skywatcher.core.module_boundaries import ALLOWED_IMPORTS, MODULE_BOUNDARIES
from skywatcher.core.pitirre_observation import ObservationAdapterError, adapt_vessel_position

ROOT = Path(__file__).resolve().parents[1]


def _row(**extra):
    return {
        "record_id": "vessel_0123456789abcdef", "source": "openwaters", "source_tier": "T2",
        "source_feed": "udp", "mode": "last_known", "observed_at": "2026-12-29T20:00:00Z",
        "mmsi": "338000001", "lat": 18.4, "lon": -66.1, "vessel_name": " SYNTHETIC  ONE",
        "operational_use_allowed": False, **extra,
    }


def test_ocean_is_the_only_active_component_and_exists():
    assert [c.component_id for c in COMPONENTS if c.status == "active"] == ["ocean"]
    ocean = get_component("ocean")
    assert ocean.domain_path.canonical == "WATER.MARITIME"
    assert (ROOT / "src" / Path(*ocean.package.split("."))).is_dir()
    assert f'path="{ocean.route}"' in (ROOT / "frontend/src/App.jsx").read_text(encoding="utf-8")


def test_planned_components_are_not_offered_in_the_navigation():
    sidebar = (ROOT / "frontend/src/components/skywatcher/Sidebar.jsx").read_text(encoding="utf-8")
    for component in COMPONENTS:
        if component.status == "planned":
            assert component.package is None and component.route is None
            assert component.label not in sidebar


def test_component_status_must_match_what_exists():
    path = validate_domain_path("LAND")
    with pytest.raises(ValueError):
        WatcherComponent("land", "LandWatcher", path, "active")
    with pytest.raises(ValueError):
        WatcherComponent("land", "LandWatcher", path, "planned", package="skywatcher.land", route="/land")
    with pytest.raises(ValueError):
        WatcherComponent("land", "LandWatcher", path, "soon")


def test_ocean_depends_on_core_only_and_corrim_combines():
    assert "src/skywatcher/ocean/**/*.py" in MODULE_BOUNDARIES["ocean"]
    assert ALLOWED_IMPORTS["ocean"] == {"core", "ocean"}
    assert [b for b, allowed in ALLOWED_IMPORTS.items() if "ocean" in allowed] == ["corrim", "ocean"]


def test_vessel_position_envelope_is_lossless_and_valid():
    row = _row()
    adapted = adapt_vessel_position(row).to_dict()

    assert (adapted["domain"], adapted["subdomain"]) == ("WATER", "MARITIME")
    assert adapted["payload"] == row
    assert adapted["evidence"]["operational_use_allowed"] is False
    schema = json.loads((ROOT / "schemas/pitirre_observation.v1.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(adapted)


def test_both_envelope_schemas_know_the_vessel_contract():
    for version in ("v1", "v2"):
        schema = json.loads((ROOT / f"schemas/pitirre_observation.{version}.schema.json").read_text(encoding="utf-8"))
        contracts = schema["properties"]["adapter"]["properties"]["legacy_contract"]["enum"]
        assert "vessel_position" in contracts and "maritime_baseline" in contracts


@pytest.mark.parametrize(
    "change",
    [{"operational_use_allowed": True}, {"operational_use_allowed": None}, {"mmsi": 338000001},
     {"lat": True}, {"lon": 181}, {"observed_at": ""}],
)
def test_vessel_position_adapter_fails_closed(change):
    with pytest.raises(ObservationAdapterError):
        adapt_vessel_position(_row(**change))
