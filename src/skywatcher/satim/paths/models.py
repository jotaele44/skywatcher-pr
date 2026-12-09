"""Typed records for SATIM dirt-path tracing."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

Point = tuple[float, float]


@dataclass(frozen=True)
class TracedPath:
    """One traced dirt-path centerline, in source-image pixel coordinates."""

    path_id: str
    candidate_class: str
    polyline_px: tuple[Point, ...]
    length_px: float
    mean_width_px: float
    width_consistency: float
    sinuosity: float | None
    mean_surface_contrast: float
    observed_fraction: float
    inferred_spans_px: tuple[tuple[Point, Point], ...]
    confidence: float
    confidence_components: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path_id": self.path_id,
            "candidate_class": self.candidate_class,
            "polyline_px": [list(p) for p in self.polyline_px],
            "length_px": self.length_px,
            "mean_width_px": self.mean_width_px,
            "width_consistency": self.width_consistency,
            "sinuosity": self.sinuosity,
            "mean_surface_contrast": self.mean_surface_contrast,
            "observed_fraction": self.observed_fraction,
            "inferred_spans_px": [[list(a), list(b)] for a, b in self.inferred_spans_px],
            "confidence": self.confidence,
            "confidence_components": dict(self.confidence_components),
        }


@dataclass(frozen=True)
class PathNode:
    """A path terminus, or a junction where a path end meets another path."""

    node_id: str
    kind: str  # "TERMINUS" | "JUNCTION"
    point_px: Point
    path_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "kind": self.kind,
            "point_px": list(self.point_px),
            "path_ids": list(self.path_ids),
        }


@dataclass(frozen=True)
class DirtPathTraceResult:
    schema_version: str
    method_version: str
    method_constants: dict[str, Any]
    source_sha256: str
    source_path: str
    width_px: int
    height_px: int
    analysis_width_px: int
    analysis_height_px: int
    roi_px: tuple[int, int, int, int] | None
    path_pixel_fraction: float
    paths: tuple[TracedPath, ...]
    nodes: tuple[PathNode, ...]
    total_length_px: float
    review_required: bool
    limitations: tuple[str, ...]

    @property
    def terminal_state(self) -> str:
        return "DIRT_PATH_CANDIDATES_TRACED" if self.paths else "NO_DIRT_PATH_TRACED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "method_version": self.method_version,
            "method_constants": dict(self.method_constants),
            "source": {"sha256": self.source_sha256, "path": self.source_path},
            "image": {
                "width_px": self.width_px,
                "height_px": self.height_px,
                "analysis_width_px": self.analysis_width_px,
                "analysis_height_px": self.analysis_height_px,
                "coordinate_system": "IMAGE_PIXEL_XY_ORIGIN_TOP_LEFT",
            },
            "roi_px": list(self.roi_px) if self.roi_px else None,
            "terminal_state": self.terminal_state,
            "path_pixel_fraction": self.path_pixel_fraction,
            "total_length_px": self.total_length_px,
            "paths": [p.to_dict() for p in self.paths],
            "nodes": [n.to_dict() for n in self.nodes],
            "review_required": self.review_required,
            "limitations": list(self.limitations),
        }
