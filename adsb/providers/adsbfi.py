"""adsb.fi open data provider: the live map's primary feed.

Keyless. Terms (https://github.com/adsbfi/opendata): one request per second,
radius at most 250 NM, personal non-commercial use only, and adsb.fi must be
credited with a link to its home page. Repeated 4xx answers can restrict the
address, so refusals back off (:mod:`adsb.providers.budget`).
"""

from __future__ import annotations

import time
from collections.abc import Callable

from .. import config
from .budget import RequestBudget
from .readsb_v2 import Opener, ReadsbV2Provider


class AdsbFiProvider(ReadsbV2Provider):
    name = "adsbfi"
    label = "adsb.fi"
    license = "adsb.fi personal non-commercial use"
    attribution = "adsb.fi"
    home_url = "https://adsb.fi"
    redistributable = False
    # The map refreshes every few seconds; tabs showing one view share an answer.
    cache_ttl_s = 4.0

    def __init__(
        self,
        *,
        api_base: str | None = None,
        budget: RequestBudget | None = None,
        opener: Opener | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__(
            api_base=api_base or config.ADSBFI_API_BASE,
            budget=budget or RequestBudget(self.name, min_interval_s=1.1, clock=clock),
            opener=opener,
            clock=clock,
        )

    def point_url(self, lat: float, lon: float, radius_nm: float) -> str:
        return f"{self.api_base}/v3/lat/{lat}/lon/{lon}/dist/{radius_nm:g}"
