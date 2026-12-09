"""Map traced dirt paths onto linear-corridor signals.

``satim_linear_corridor.CorridorObservation`` scores corridors from signal
strengths in [0, 1] that were previously entered by hand. This module derives
the imagery-measurable ones from a :class:`TracedPath`, so a traced track can
be scored by the existing corridor engine. Signals the tracer cannot see
(utility assets, drainage, recurrence) are left out rather than set to zero:
missing is not negative evidence.
"""

from __future__ import annotations

from .models import DirtPathTraceResult, TracedPath


def corridor_signals(path: TracedPath, result: DirtPathTraceResult) -> dict[str, float]:
    """Return ``CorridorSignal`` name -> strength for one traced path."""
    sinuosity = path.sinuosity if path.sinuosity is not None else 10.0
    has_node_evidence = any(
        node.kind == "JUNCTION" and path.path_id in node.path_ids for node in result.nodes
    )
    contrast = min(1.0, max(0.0, path.mean_surface_contrast / 0.25))
    return {
        "UNPAVED_LINEAR_CLEARING": round(path.confidence, 4),
        "VEGETATION_BREAK": round(contrast, 4),
        "SURFACE_CONTRAST": round(contrast, 4),
        "CONTINUITY": round(path.observed_fraction, 4),
        # Winding mountain tracks are still coherent; only penalise
        # sinuosity well beyond switchback geometry.
        "LINEARITY": round(max(0.0, min(1.0, 1.0 - (sinuosity - 1.0) / 4.0)), 4),
        "WIDTH_CONSISTENCY": path.width_consistency,
        "JUNCTION_OR_TERMINUS_EVIDENCE": 1.0 if has_node_evidence else 0.5,
    }
