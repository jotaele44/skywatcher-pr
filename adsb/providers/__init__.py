"""
ADS-B providers — registry.

``get_provider(name)`` returns a provider instance. Names: ``adsbfi`` (adsb.fi
open data, keyless), ``opensky`` (OpenSky Network, OAuth2 client credentials with
anonymous fallback), ``adsblol`` (adsb.lol public API, keyless, ODbL-1.0 data) and
``flyitalyadsb`` (free key).
"""

from __future__ import annotations

from .adsbfi import AdsbFiProvider
from .adsblol import AdsbLolProvider
from .base import AdsbProvider, ProviderError
from .budget import BudgetExceeded, RequestBudget
from .flyitaly import FlyItalyProvider
from .opensky import OpenSkyProvider

_PROVIDERS: dict[str, type[AdsbProvider]] = {
    "opensky": OpenSkyProvider,
    "opensky-network": OpenSkyProvider,
    "adsblol": AdsbLolProvider,
    "adsb.lol": AdsbLolProvider,
    "adsbfi": AdsbFiProvider,
    "adsb.fi": AdsbFiProvider,
    "flyitalyadsb": FlyItalyProvider,
}

_INSTANCES: dict[str, AdsbProvider] = {}


def available_providers() -> list[str]:
    return ["adsbfi", "opensky", "adsblol", "flyitalyadsb"]


def get_provider(name: str) -> AdsbProvider:
    key = (name or "").strip().lower()
    cls = _PROVIDERS.get(key)
    if cls is None:
        raise ProviderError(f"unknown provider {name!r}; choose one of {available_providers()}")
    # Keyed by feed, not alias: two instances would each count the allowance.
    if cls.name not in _INSTANCES:
        _INSTANCES[cls.name] = cls()
    return _INSTANCES[cls.name]


__all__ = [
    "AdsbProvider",
    "ProviderError",
    "get_provider",
    "available_providers",
    "AdsbFiProvider",
    "AdsbLolProvider",
    "BudgetExceeded",
    "FlyItalyProvider",
    "RequestBudget",
    "OpenSkyProvider",
]
