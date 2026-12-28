"""SATIM scene sweep: unprompted inventory of notable ground features in one image.

The sweep asks a vision model what is visible without telling it what or where to
look, then tests every claim with code. Any runner may supply the model's answer:
this package builds the request and checks the result; it calls no provider.
"""

from .contract import (
    RESULT_SCHEMA_VERSION,
    SweepResultError,
    saved_result,
    select_frame,
    validate_raw,
)
from .request import PROMPT_VERSION, SweepRequest, build_request
from .sweep import METHOD_VERSION, SweepAnalysis, analyse
from .tiling import TILING_VERSION, View, make_views

__all__ = [
    "METHOD_VERSION",
    "PROMPT_VERSION",
    "RESULT_SCHEMA_VERSION",
    "TILING_VERSION",
    "SweepAnalysis",
    "SweepRequest",
    "SweepResultError",
    "View",
    "analyse",
    "build_request",
    "make_views",
    "saved_result",
    "select_frame",
    "validate_raw",
]
