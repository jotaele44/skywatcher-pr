#!/usr/bin/env python3
"""Compare a fresh runtime receipt with the committed one.

Rendered from thehub-pr/federation-templates/gui/check_runtime_receipt.py.
Do not hand-edit - template-drift.yml fails the build if you do. Change the
template and re-render. The rule this serves is in thehub-pr
federation-audit/README.md, "Runtime receipts".

The committed receipt (.federation/runtime-receipt.json) is the evidence the
federation auditor reads. CI re-runs the same Playwright spec on every change and
this script fails unless the fresh run observed what the committed receipt
claims:

- the same repository and the same bound paths;
- the same dimensions, each with the same result;
- the same checks, matched by id, with the same kind, target and device;
- the same outcome for every check.

It ignores when, where and on which commit each run happened (generated_at, run,
subject_commit, generator) and the free-text detail of a check. The auditor, not
this script, decides whether the committed receipt is fresh for the audited commit.

Stdlib only. Exit status: 0 the receipts match, 1 they differ, 2 a receipt is
missing or is not a receipt.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "federation.gui-runtime-receipt/1.0"
CheckKey = tuple[str, Any, Any, Any]


class ReceiptError(Exception):
    """A receipt that cannot be compared at all."""


def load(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ReceiptError(f"{path}: not found") from exc
    except (OSError, ValueError) as exc:
        raise ReceiptError(f"{path}: unreadable: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise ReceiptError(f"{path}: not a {SCHEMA_VERSION} receipt")
    if not isinstance(data.get("dimensions"), dict):
        raise ReceiptError(f"{path}: has no dimensions object")
    return data


def _index(
    receipt: dict[str, Any], label: str
) -> tuple[dict[str, Any], dict[str, tuple[CheckKey, Any]], list[str]]:
    """Return dimension results, checks by id, and structural problems."""
    results: dict[str, Any] = {}
    checks: dict[str, tuple[CheckKey, Any]] = {}
    problems: list[str] = []
    for dimension, body in sorted(receipt["dimensions"].items()):
        if not isinstance(body, dict) or not isinstance(body.get("checks"), list):
            problems.append(f"{label}: dimension {dimension} has no checks list")
            continue
        results[dimension] = body.get("result")
        for entry in body["checks"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                problems.append(f"{label}: dimension {dimension} has a check without an id")
                continue
            check_id = entry["id"]
            if check_id in checks:
                problems.append(f"{label}: check id {check_id} repeats")
            key = (dimension, entry.get("kind"), entry.get("target"), entry.get("device"))
            checks[check_id] = (key, entry.get("outcome"))
    return results, checks, problems


def _describe(key: CheckKey) -> str:
    dimension, kind, target, device = key
    where = f"{target} on {device}" if device else f"{target}"
    return f"{dimension}/{kind} {where}"


def compare(committed: dict[str, Any], fresh: dict[str, Any]) -> list[str]:
    """Every way the fresh run differs from the committed receipt."""
    problems: list[str] = []
    if str(committed.get("repository", "")).lower() != str(fresh.get("repository", "")).lower():
        problems.append(
            f"repository: committed {committed.get('repository')!r}, fresh {fresh.get('repository')!r}"
        )
    if sorted(committed.get("bound_paths") or []) != sorted(fresh.get("bound_paths") or []):
        problems.append(
            f"bound_paths: committed {committed.get('bound_paths')}, fresh {fresh.get('bound_paths')}"
        )
    old_results, old_checks, old_problems = _index(committed, "committed")
    new_results, new_checks, new_problems = _index(fresh, "fresh")
    problems += old_problems + new_problems
    for dimension in sorted(set(old_results) | set(new_results)):
        old = old_results.get(dimension, "absent")
        new = new_results.get(dimension, "absent")
        if old != new:
            problems.append(f"{dimension}: committed {old}, fresh {new}")
    for check_id in sorted(set(old_checks) - set(new_checks)):
        problems.append(f"check {check_id}: in the committed receipt, not observed in the fresh run")
    for check_id in sorted(set(new_checks) - set(old_checks)):
        problems.append(f"check {check_id}: observed in the fresh run, not in the committed receipt")
    for check_id in sorted(set(old_checks) & set(new_checks)):
        (old_key, old_outcome), (new_key, new_outcome) = old_checks[check_id], new_checks[check_id]
        if old_key != new_key:
            problems.append(
                f"check {check_id}: committed {_describe(old_key)}, fresh {_describe(new_key)}"
            )
        elif old_outcome != new_outcome:
            problems.append(f"check {check_id}: committed {old_outcome}, fresh {new_outcome}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--committed", type=Path, default=Path(".federation/runtime-receipt.json"))
    parser.add_argument("--fresh", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        committed = load(args.committed)
        fresh = load(args.fresh)
    except ReceiptError as exc:
        print(f"runtime receipt: {exc}", file=sys.stderr)
        return 2
    problems = compare(committed, fresh)
    if problems:
        print(
            "runtime receipt: the fresh run does not match the committed receipt.\n"
            "Re-run the spec, commit the new receipt with the change that explains it,\n"
            "and update runtime_evidence in .federation/gui_backend_contract.json to match.",
            file=sys.stderr,
        )
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    count = sum(len(body.get("checks", [])) for body in committed["dimensions"].values())
    results = ", ".join(f"{name} {body.get('result')}" for name, body in committed["dimensions"].items())
    print(f"runtime receipt: matches the committed receipt ({count} checks; {results})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
