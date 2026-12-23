"""SATIM Visual Analysis Engine (VAE) capability catalog.

The catalog at ``configs/visual_reasoning/satim_vae_capability_catalog_v0_1.json``
lists every visual element the VAE should identify and process, with the evidence
each one needs, the alternatives it must rule out, what it may never imply, and the
honest implementation status of each. This module loads it, checks its internal
consistency and renders the human-readable copy in
``docs/SATIM_VAE_CAPABILITY_CATALOG.md``.

Listing an element is a requirement, not a claim that it exists: the ``status`` field
is the claim. Regenerate the Markdown after editing the JSON with::

    python3 -c "import sys; sys.path.insert(0, 'src'); \\
        from skywatcher.satim.capabilities import write_markdown; write_markdown()"
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from skywatcher.core.resource_root import resource_root

REPO_ROOT = resource_root()
CATALOG_PATH = REPO_ROOT / "configs" / "visual_reasoning" / "satim_vae_capability_catalog_v0_1.json"
SCHEMA_PATH = REPO_ROOT / "schemas" / "satim_vae_capability_catalog_v0_1.schema.json"
MARKDOWN_PATH = REPO_ROOT / "docs" / "SATIM_VAE_CAPABILITY_CATALOG.md"

STATUS_ORDER = (
    "PIXEL_DETECTOR_PROVISIONAL",
    "SCORING_ENGINE_ONLY",
    "UPSTREAM_EXTRACTION",
    "DECLARED_IN_SPEC",
    "PROPOSED",
)
# Statuses that claim code exists; such elements must name the code.
IMPLEMENTED_STATUSES = frozenset(STATUS_ORDER[:3])
_SCHEMA_PATH = "schemas/satim_vae_capability_catalog_v0_1.schema.json"
_GENERATED_NOTICE = (
    "<!-- Generated from configs/visual_reasoning/satim_vae_capability_catalog_v0_1.json"
    " by skywatcher.satim.capabilities.render_markdown. Edit the JSON, then regenerate. -->"
)


def load_catalog(path: Path | None = None) -> dict[str, Any]:
    """Return the parsed catalog."""
    with open(path or CATALOG_PATH, encoding="utf-8") as handle:
        catalog: dict[str, Any] = json.load(handle)
    return catalog


def elements_by_id(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {element["id"]: element for element in catalog["elements"]}


def crosswalk_keys(catalog: dict[str, Any]) -> set[str]:
    """Every ``source:value`` crosswalk key mapped by some element."""
    return {key for element in catalog["elements"] for key in element["crosswalk"]}


def validate_catalog(catalog: dict[str, Any], *, repo_root: Path | None = None) -> list[str]:
    """Return consistency problems the JSON schema cannot express (empty when clean)."""
    root = repo_root or REPO_ROOT
    problems: list[str] = []
    family_ids = [family["id"] for family in catalog["families"]]
    if len(set(family_ids)) != len(family_ids):
        problems.append("duplicate family id")
    ids = [element["id"] for element in catalog["elements"]]
    for element_id, count in Counter(ids).items():
        if count > 1:
            problems.append(f"{element_id}: duplicate element id")
    known = set(ids)
    for element in catalog["elements"]:
        element_id = element["id"]
        if element["family"] not in family_ids:
            problems.append(f"{element_id}: unknown family {element['family']}")
        for dependency in element["depends_on"]:
            if dependency == element_id:
                problems.append(f"{element_id}: depends on itself")
            elif dependency not in known:
                problems.append(f"{element_id}: unknown dependency {dependency}")
        for implementation in element["implementations"]:
            if not (root / implementation).exists():
                problems.append(f"{element_id}: implementation path missing: {implementation}")
        status = element["status"]
        if status in IMPLEMENTED_STATUSES and not element["implementations"]:
            problems.append(f"{element_id}: status {status} names no implementation")
        if status not in IMPLEMENTED_STATUSES and element["implementations"]:
            problems.append(f"{element_id}: status {status} but names implementations")
        if status == "UPSTREAM_EXTRACTION" and element["owner"] == "SATIM":
            problems.append(
                f"{element_id}: UPSTREAM_EXTRACTION names the non-SATIM grouping that extracts it"
            )
    return problems


def summary(catalog: dict[str, Any]) -> dict[str, Any]:
    elements = catalog["elements"]
    return {
        "elements": len(elements),
        "by_status": {s: sum(1 for e in elements if e["status"] == s) for s in STATUS_ORDER},
        "by_priority": {
            p: sum(1 for e in elements if e["priority"] == p) for p in ("P0", "P1", "P2", "P3")
        },
    }


def _cell(values: list[str]) -> str:
    return "; ".join(values).replace("|", "\\|") if values else "—"


def render_markdown(catalog: dict[str, Any]) -> str:
    """Render the catalog as the Markdown kept in ``docs/``."""
    counts = summary(catalog)
    lines = [
        f"# {catalog['title']}",
        "",
        _GENERATED_NOTICE,
        "",
        catalog["scope"],
        "",
        f"Authority: `{catalog['authority']}`. Schema: `{_SCHEMA_PATH}`.",
        "",
        "## Global guardrails",
        "",
        *[f"- {rule}" for rule in catalog["global_guardrails"]],
        "",
        "## Status",
        "",
        "| Status | Elements | Meaning |",
        "|---|---:|---|",
        *[
            f"| `{status}` | {counts['by_status'][status]} | {catalog['status_definitions'][status]} |"
            for status in STATUS_ORDER
        ],
        f"| **Total** | **{counts['elements']}** | |",
        "",
        "| Priority | Elements | Meaning |",
        "|---|---:|---|",
        *[
            f"| {priority} | {counts['by_priority'][priority]} | {meaning} |"
            for priority, meaning in catalog["priority_definitions"].items()
        ],
        "",
    ]
    for family in catalog["families"]:
        members = [e for e in catalog["elements"] if e["family"] == family["id"]]
        lines += [
            f"## {family['name']} (`{family['id']}`)",
            "",
            "| ID | Element | Status | Pri | Geometry | Must rule out | Never implies | Code |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for e in members:
            owner = f" ({e['owner']})" if e["owner"] != "SATIM" else ""
            code = _cell([f"`{path}`" for path in e["implementations"]])
            lines.append(
                f"| {e['id']} | **{e['name']}**{owner} — {e['definition']} | `{e['status']}` | {e['priority']} "
                f"| {e['geometry']} | {_cell(e['negative_controls'])} | {_cell(e['never_implies'])} | {code} |"
            )
        lines.append("")
    lines += [
        "## Out of scope",
        "",
        "The VAE must not identify or output the following, whatever the imagery shows.",
        "",
        "| Element | Reason |",
        "|---|---|",
        *[f"| {item['element']} | {item['reason']} |" for item in catalog["out_of_scope"]],
        "",
        "Each element's required evidence, terminal states, dependencies and crosswalk to existing",
        "SATIM classes are in the JSON catalog.",
        "",
    ]
    return "\n".join(lines)


def write_markdown(path: Path | None = None) -> Path:
    target = path or MARKDOWN_PATH
    target.write_text(render_markdown(load_catalog()), encoding="utf-8")
    return target
