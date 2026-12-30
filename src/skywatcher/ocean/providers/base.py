"""What a live vessel source has to provide."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any


class OceanProviderError(Exception):
    """The source could not be reached or returned something unusable."""


class VesselNotFound(OceanProviderError):
    """The source does not know this vessel."""


class RateLimited(OceanProviderError):
    """A request limit was reached, ours or the source's."""


class OceanProvider(ABC):
    name: str

    @abstractmethod
    def fetch_vessels(self, bbox: Sequence[float]) -> dict[str, Any]:
        """Last known positions inside ``(west, south, east, north)``.

        Returns ``vessels`` (vessel position records), ``attribution`` (credit
        lines that must be shown), ``truncated`` and ``rejected`` (rows without a
        usable identity, time or position).
        """

    @abstractmethod
    def fetch_track(self, mmsi: str, hours: int) -> dict[str, Any]:
        """Positions of one vessel over the last ``hours``, oldest first.

        Returns ``mmsi``, ``points`` (``observed_at``, ``lat``, ``lon``,
        ``sog_kn``, ``cog_deg``, ``new_leg``) and ``attribution``.
        """
