"""SATIM dirt-path (unpaved track) tracing among vegetation."""

from .corridor import corridor_signals
from .models import DirtPathTraceResult, PathNode, TracedPath
from .tracer import (
    CANDIDATE_CLASS,
    METHOD_VERSION,
    render_overlay,
    soil_score,
    trace_dirt_paths,
    trace_dirt_paths_in_image,
)

__all__ = [
    "CANDIDATE_CLASS",
    "METHOD_VERSION",
    "DirtPathTraceResult",
    "PathNode",
    "TracedPath",
    "corridor_signals",
    "render_overlay",
    "soil_score",
    "trace_dirt_paths",
    "trace_dirt_paths_in_image",
]
