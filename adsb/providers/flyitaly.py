"""FlyItalyADSB provider: optional, off unless ``FLYITALYADSB_API_KEY`` is set.

A free key comes from https://flyitalyadsb.com/data/api/. The API advertises the
ADS-B Exchange v2 layout. Its keyless answer was checked (HTTP 401, key missing);
an answer with a key, and its coverage of Puerto Rico, were not. Run
``scripts/adsb_coverage.py`` with a key before relying on it.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from .. import config
from .budget import RequestBudget
from .readsb_v2 import Opener, ReadsbV2Provider


class FlyItalyProvider(ReadsbV2Provider):
    name = "flyitalyadsb"
    label = "FlyItalyADSB"
    license = "FlyItalyADSB API terms"
    attribution = "FlyItalyADSB"
    home_url = "https://flyitalyadsb.com"
    redistributable = False

    def __init__(
        self,
        *,
        api_key: str | None = None,
        api_base: str | None = None,
        budget: RequestBudget | None = None,
        opener: Opener | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.api_key = config.FLYITALYADSB_API_KEY if api_key is None else api_key
        super().__init__(
            api_base=api_base or config.FLYITALYADSB_API_BASE,
            budget=budget or RequestBudget(self.name, min_interval_s=2.0, clock=clock),
            opener=opener,
            clock=clock,
        )

    def extra_headers(self) -> dict[str, str]:
        return {"X-Api-Key": self.api_key} if self.api_key else {}

    def point_url(self, lat: float, lon: float, radius_nm: float) -> str:
        return f"{self.api_base}/lat/{lat}/lon/{lon}/dist/{radius_nm:g}/"

    def hex_url(self, hex_id: str) -> str:
        return f"{self.api_base}/hex/{hex_id}/"

    def military_url(self) -> str:
        return f"{self.api_base}/mil/"
