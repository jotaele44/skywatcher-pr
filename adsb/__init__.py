"""
ADS-B — live aircraft positions from free networks (adsb.fi, OpenSky, adsb.lol).

``collector.py`` polls the feeds within their allowances, ``fusion.py`` combines
them into one record per aircraft, and ``sink.py`` stores what the recorder keeps.
``providers/`` holds one client per feed, ``heatmap.py`` decodes adsb.lol replay
chunks. The ``/live`` map's backend endpoints are built on these.

It does not replace the FR24 screenshot/OCR corpus, which remains the source for
historical reconstruction.

Entry points: the ``/live`` page, ``python scripts/adsb_poll.py`` (one poll, or
``--loop`` to record) and ``python scripts/adsb_coverage.py`` (compare the feeds).
"""

from .models import StateVector

__all__ = ["StateVector"]
