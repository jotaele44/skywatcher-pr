"""Skywatcher imagery ecosystem registry.

``configs/imagery_ecosystem_registry_v0_1.json`` maps every module, script, skill,
service and GUI surface that touches satellite, aerial or map-screenshot imagery to
its owning grouping (Core, RLSM, SATIM, FPIM, CORRIM, FR24 ingest, ...), the pipeline
stages it serves, the end-to-end workflows it takes part in, and its place in the
reorganization plan. This module loads the registry, checks it against the
repository (every imagery file covered exactly once, groupings agreeing with the
boundary manifest in :mod:`skywatcher.core.module_boundaries`) and renders
``docs/IMAGERY_ECOSYSTEM.md``.

Regenerate the Markdown after editing the JSON with::

    python3 -c "import sys; sys.path.insert(0, 'src'); \\
        from skywatcher.core.imagery_ecosystem import write_markdown; write_markdown()"
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from skywatcher.core.module_boundaries import MODULE_BOUNDARIES

REPO_ROOT = Path(__file__).resolve().parents[3]
REGISTRY_PATH = REPO_ROOT / "configs" / "imagery_ecosystem_registry_v0_1.json"
SCHEMA_PATH = REPO_ROOT / "schemas" / "imagery_ecosystem_registry_v0_1.schema.json"
MARKDOWN_PATH = REPO_ROOT / "docs" / "IMAGERY_ECOSYSTEM.md"

# Plan actions that relocate code or need a destination.
_NEEDS_TARGET_PATH = frozenset({"MOVE"})
_NEEDS_TARGET_GROUPING = frozenset({"RECLASSIFY"})
_SCHEMA_AND_CATALOG_LINE = (
    "Schema: `schemas/imagery_ecosystem_registry_v0_1.schema.json`. "
    "What each SATIM visual element requires: "
    "[SATIM VAE capability catalog](SATIM_VAE_CAPABILITY_CATALOG.md)."
)
_GENERATED_NOTICE = (
    "<!-- Generated from configs/imagery_ecosystem_registry_v0_1.json by"
    " skywatcher.core.imagery_ecosystem.render_markdown. Edit the JSON, then regenerate. -->"
)


def load_registry(path: Path | None = None) -> dict[str, Any]:
    """Return the parsed registry."""
    with open(path or REGISTRY_PATH, encoding="utf-8") as handle:
        registry: dict[str, Any] = json.load(handle)
    return registry


def _expand(root: Path, pattern: str) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.glob(pattern) if p.is_file())


def discovered_files(registry: dict[str, Any], *, repo_root: Path | None = None) -> set[str]:
    """Files the registry's discovery globs say must be covered by a component."""
    root = repo_root or REPO_ROOT
    found: set[str] = set()
    for pattern in registry["discovery"]:
        found.update(_expand(root, pattern))
    return found - set(registry["discovery_exclusions"])


def file_owners(registry: dict[str, Any], *, repo_root: Path | None = None) -> dict[str, list[str]]:
    """Repository file -> ids of the components whose paths cover it."""
    root = repo_root or REPO_ROOT
    owners: dict[str, list[str]] = {}
    for component in registry["components"]:
        for pattern in component["paths"]:
            for rel in _expand(root, pattern):
                owners.setdefault(rel, []).append(component["id"])
    return owners


def boundary_buckets(*, repo_root: Path | None = None) -> dict[str, str]:
    """Repository file -> boundary-manifest bucket, for every classified file."""
    root = repo_root or REPO_ROOT
    buckets: dict[str, str] = {}
    for bucket, patterns in MODULE_BOUNDARIES.items():
        for pattern in patterns:
            for rel in _expand(root, pattern):
                buckets[rel] = bucket
    return buckets


def validate_registry(registry: dict[str, Any], *, repo_root: Path | None = None) -> list[str]:
    """Return problems the JSON schema cannot express (empty when clean)."""
    root = repo_root or REPO_ROOT
    problems: list[str] = []
    stages = {stage["id"] for stage in registry["stages"]}
    groupings = {grouping["id"]: grouping for grouping in registry["groupings"]}
    phases = {phase["phase"] for phase in registry["phases"]}
    components = {}
    for element_id, count in Counter(c["id"] for c in registry["components"]).items():
        if count > 1:
            problems.append(f"{element_id}: duplicate component id")
    for component in registry["components"]:
        cid = component["id"]
        components[cid] = component
        if component["grouping"] not in groupings:
            problems.append(f"{cid}: unknown grouping {component['grouping']}")
        for stage in component["stages"]:
            if stage not in stages:
                problems.append(f"{cid}: unknown stage {stage}")
        for pattern in component["paths"]:
            if not _expand(root, pattern):
                problems.append(f"{cid}: path matches nothing: {pattern}")
        plan = component["plan"]
        action = plan["action"]
        if (action == "KEEP") != (plan["phase"] is None):
            problems.append(f"{cid}: phase must be null exactly when the action is KEEP")
        if plan["phase"] is not None and plan["phase"] not in phases:
            problems.append(f"{cid}: unknown phase {plan['phase']}")
        if action == "CLASSIFIED_IN_PLACE" and plan["phase"] != 0:
            problems.append(f"{cid}: CLASSIFIED_IN_PLACE is phase 0")
        if action in _NEEDS_TARGET_PATH and not plan["target_path"]:
            problems.append(f"{cid}: {action} needs target_path")
        if action in _NEEDS_TARGET_GROUPING:
            target = plan["target_grouping"]
            if target not in groupings:
                problems.append(f"{cid}: RECLASSIFY needs a known target_grouping")
            elif target == component["grouping"]:
                problems.append(f"{cid}: RECLASSIFY target_grouping equals grouping")
        elif plan["target_grouping"] is not None:
            problems.append(f"{cid}: target_grouping is only for RECLASSIFY")

    owners = file_owners(registry, repo_root=root)
    for rel, ids in sorted(owners.items()):
        if len(ids) > 1:
            problems.append(f"{rel}: covered by several components {ids}")
    for rel in sorted(discovered_files(registry, repo_root=root) - set(owners)):
        problems.append(f"{rel}: imagery file not covered by any component")

    buckets = boundary_buckets(repo_root=root)
    for rel, ids in sorted(owners.items()):
        bucket = buckets.get(rel)
        component = components.get(ids[0])
        if bucket is None or component is None:
            continue
        expected = groupings.get(component["grouping"], {}).get("boundary_bucket")
        if expected != bucket:
            problems.append(
                f"{rel}: {component['id']} groups it as {component['grouping']} "
                f"but module_boundaries puts it in {bucket!r}"
            )

    for workflow in registry["workflows"]:
        wid = workflow["id"]
        for step in workflow["steps"]:
            if step["stage"] not in stages:
                problems.append(f"{wid}: unknown stage {step['stage']}")
            for cid in step["components"]:
                if cid not in components:
                    problems.append(f"{wid}: unknown component {cid}")
                elif step["stage"] not in components[cid]["stages"]:
                    problems.append(f"{wid}: {cid} does not serve stage {step['stage']}")
        for doc in workflow["docs"]:
            if not (root / doc).exists():
                problems.append(f"{wid}: doc missing: {doc}")
    for grouping in registry["groupings"]:
        spec = grouping["spec"]
        if spec and not (root / spec).exists():
            problems.append(f"{grouping['id']}: spec missing: {spec}")
        bucket = grouping["boundary_bucket"]
        if bucket is not None and bucket not in MODULE_BOUNDARIES:
            problems.append(f"{grouping['id']}: unknown boundary bucket {bucket}")
    return problems


def _code(values: list[str]) -> str:
    return "<br>".join(f"`{v}`" for v in values)


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def render_markdown(registry: dict[str, Any]) -> str:
    """Render the registry as the Markdown kept in ``docs/``."""
    components = registry["components"]
    by_grouping = Counter(c["grouping"] for c in components)
    stage_names = {s["id"]: s["name"] for s in registry["stages"]}
    names = {c["id"]: c["name"] for c in components}
    lines = [
        f"# {registry['title']}",
        "",
        _GENERATED_NOTICE,
        "",
        registry["scope"],
        "",
        _SCHEMA_AND_CATALOG_LINE,
        "",
        "## Groupings",
        "",
        "| Grouping | Role | Boundary bucket | Spec | Components |",
        "|---|---|---|---|---:|",
    ]
    for g in registry["groupings"]:
        bucket = f"`{g['boundary_bucket']}`" if g["boundary_bucket"] else "—"
        spec = (
            f"[`{g['spec']}`]({Path(g['spec']).name if g['spec'].startswith('docs/') else '../' + g['spec']})"
            if g["spec"]
            else "—"
        )
        lines.append(
            f"| **{g['name']}** (`{g['id']}`) | {g['description']} | {bucket} | {spec} | {by_grouping[g['id']]} |"
        )
    lines += ["", "## Pipeline stages", "", "| # | Stage | What happens |", "|---:|---|---|"]
    for index, s in enumerate(registry["stages"], 1):
        lines.append(f"| {index} | **{s['name']}** (`{s['id']}`) | {s['description']} |")
    lines += ["", "## Workflows", ""]
    for w in registry["workflows"]:
        lines += [f"### {w['id']} {w['name']}", "", w["summary"], ""]
        for step in w["steps"]:
            parts = ", ".join(f"{cid} {names.get(cid, '?')}" for cid in step["components"])
            lines.append(f"1. **{stage_names.get(step['stage'], step['stage'])}**: {parts}")
        extras = []
        if w["entrypoints"]:
            extras.append("Entry points: " + ", ".join(f"`{e}`" for e in w["entrypoints"]))
        if w["gui_capabilities"]:
            extras.append("GUI capabilities: " + ", ".join(f"`{g}`" for g in w["gui_capabilities"]))
        if w["docs"]:
            extras.append("Docs: " + ", ".join(f"`{d}`" for d in w["docs"]))
        lines += ["", *[f"- {e}" for e in extras], ""]
    lines += ["## Components", ""]
    for g in registry["groupings"]:
        members = [c for c in components if c["grouping"] == g["id"]]
        if not members:
            continue
        lines += [
            f"### {g['name']}",
            "",
            "| ID | Component | Kind | Stages | Paths | Plan |",
            "|---|---|---|---|---|---|",
        ]
        for c in members:
            plan = c["plan"]
            action = f"`{plan['action']}`" + (
                f" (phase {plan['phase']})" if plan["phase"] is not None else ""
            )
            if plan["target_path"]:
                # Plain text, not a code path: the destination does not exist yet,
                # and docs-sync treats backticked paths as claims that it does.
                action += f" → planned location {plan['target_path']}"
            if plan["target_grouping"]:
                action += f" → {plan['target_grouping']}"
            if plan["note"]:
                action += f"<br>{_cell(plan['note'])}"
            stages = ", ".join(stage_names.get(s, s) for s in c["stages"])
            lines.append(
                f"| {c['id']} | **{c['name']}** — {_cell(c['summary'])} | {c['kind']} | {stages} "
                f"| {_code(c['paths'])} | {action} |"
            )
        lines.append("")
    lines += ["## Reorganization plan", ""]
    for p in registry["phases"]:
        lines += [f"### Phase {p['phase']}: {p['name']}", "", p["description"], ""]
        members = [c for c in components if c["plan"]["phase"] == p["phase"]]
        for c in members:
            lines.append(f"- {c['id']} {c['name']} — `{c['plan']['action']}`")
        if members:
            lines.append("")
    lines += [
        "Every move keeps a re-export shim at the old path, recorded in `SHIM_MODULE_BUCKETS`,",
        "until phase 4; GUI-parity mappings and docs move in the same change as the code.",
        "",
    ]
    return "\n".join(lines)


def write_markdown(path: Path | None = None) -> Path:
    target = path or MARKDOWN_PATH
    target.write_text(render_markdown(load_registry()), encoding="utf-8")
    return target
