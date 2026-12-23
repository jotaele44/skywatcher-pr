"""What a sweep result must look like, whoever ran the model."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

import jsonschema

from skywatcher.core.resource_root import resource_root
from skywatcher.satim.capabilities import elements_by_id, load_catalog

SCHEMA_PATH = resource_root() / "schemas" / "satim_scene_sweep_v0_1.schema.json"
RESULT_SCHEMA_VERSION = "satim.scene_sweep.result.v0.1"
UNCATALOGUED = "UNCATALOGUED"
MAX_FEATURES = 40


class SweepResultError(ValueError):
    """The result cannot be used; the message is safe to show to a user."""


@lru_cache(maxsize=1)
def _schema() -> dict[str, Any]:
    schema: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return schema


@lru_cache(maxsize=1)
def catalog_elements() -> dict[str, dict[str, Any]]:
    return elements_by_id(load_catalog())


def model_output_schema() -> dict[str, Any]:
    """Schema for the model's own answer, without keywords structured output rejects."""
    unsupported = {"minItems", "maxItems", "maxLength", "minLength", "minimum", "maximum", "pattern", "$comment"}

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {key: strip(value) for key, value in node.items() if key not in unsupported}
        return [strip(value) for value in node] if isinstance(node, list) else node

    result: dict[str, Any] = strip(_schema()["$defs"]["model_answer"])
    result["properties"]["features"]["items"] = strip(_schema()["$defs"]["raw_feature"])
    return result


def _check(document: Any, schema: dict[str, Any]) -> None:
    error = jsonschema.exceptions.best_match(jsonschema.Draft202012Validator(schema).iter_errors(document))
    if error is not None:
        where = "/".join(str(part) for part in error.absolute_path) or "top level"
        raise SweepResultError(f"The sweep result is not valid at {where}: {error.message[:200]}")


def validate_raw(answer: Any) -> list[dict[str, Any]]:
    """Validate one model answer and return its features."""
    _check(answer, {"$defs": _schema()["$defs"], "$ref": "#/$defs/model_answer"})
    features: list[dict[str, Any]] = answer["features"]
    return features


def saved_result(
    *, source_sha256: str, prompt_version: str, tiling_version: str, runner: dict[str, Any],
    answer: dict[str, Any], panel_text: str | None,
) -> dict[str, Any]:
    """Wrap one answer so it can be replayed later without calling a model."""
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "frames": [
            {
                "source_sha256": source_sha256,
                "prompt_version": prompt_version,
                "tiling_version": tiling_version,
                "runner": runner,
                "panel_text": panel_text,
                "answer": answer,
            }
        ],
    }


def select_frame(document: Any, source_sha256: str, tiling_version: str) -> dict[str, Any]:
    """The saved frame for this exact image. Never falls back to another image's result."""
    _check(document, _schema())
    for frame in document["frames"]:
        if frame["source_sha256"] == source_sha256:
            if frame["tiling_version"] != tiling_version:
                raise SweepResultError("The saved result was made with a different tiling version; run the sweep again.")
            return dict(frame)
    raise SweepResultError("The saved result file has no entry for this image.")
