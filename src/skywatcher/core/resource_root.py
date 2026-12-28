"""Where committed data files live, in a checkout and in the frozen desktop app."""

from __future__ import annotations

import sys
from pathlib import Path


def resource_root() -> Path:
    """Repository root, or the bundle root when frozen.

    The bundle mirrors the repository except that ``src/`` is dropped, so counting
    parent directories from a module gives the wrong folder there.
    """
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else Path(__file__).resolve().parents[3]
