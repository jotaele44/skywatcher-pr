"""
ADS-B providers — base interface.

Defines the provider contract: pull live aircraft state vectors for a bbox.
Mirrors ``imagery/providers/base.py``'s shape so the two "fetch third-party
geodata" pipelines in this repo stay consistent, without sharing code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from ..models import StateVector

if TYPE_CHECKING:
    from .budget import RequestBudget


class ProviderError(Exception):
    """Raised for provider misconfiguration or non-recoverable fetch failure."""


class AdsbProvider(ABC):
    """Common contract for automated aircraft-state-vector feeds.

    ``license`` and ``redistributable`` travel with every stored row: a feed
    whose terms allow personal use only must never leave through an export.
    """

    name: str = "base"
    label: str = "base"
    license: str = ""
    attribution: str = ""
    home_url: str = ""
    redistributable: bool = False
    budget: RequestBudget

    @abstractmethod
    def fetch_states(self, bbox: list[float]) -> list[StateVector]:
        """Return current state vectors within ``bbox``.

        ``bbox`` is ``(west, south, east, north)`` in WGS84 decimal degrees,
        matching ``imagery``'s convention.
        """

    @abstractmethod
    def fetch_area(self, bbox: list[float], *, keep: int = 0) -> dict[str, Any]:
        """One live poll of ``bbox`` as ``{"now_s", "aircraft"}`` readsb records.

        Not retried and not cached: the caller polls again anyway. ``keep`` is
        the part of the daily allowance this call may not touch.
        """
