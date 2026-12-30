"""OceanWatcher configuration, read from the environment once at import."""

from __future__ import annotations

import os

# west, south, east, north: Puerto Rico, the Mona Passage, Vieques, Culebra and
# the approaches from the Virgin Islands.
DEFAULT_BBOX = (-68.5, 17.3, -64.4, 19.2)

# ── Open Waters (AIS aggregator; free for non-commercial use) ────────────────
# https://openwaters.io/terms/ requires a User-Agent naming the application, its
# version and a contact. The repository URL is the contact.
OPENWATERS_API_BASE = os.getenv("OPENWATERS_API_BASE", "https://ais.openwaters.io").rstrip("/")
OPENWATERS_USER_AGENT = os.getenv(
    "OPENWATERS_USER_AGENT", "skywatcher-pr/0.1 (+https://github.com/jotaele44/skywatcher-pr)"
)
# Optional personal token; it raises the limits and is never sent to the browser.
OPENWATERS_TOKEN = os.getenv("OPENWATERS_TOKEN", "").strip()
FETCH_TIMEOUT_S = float(os.getenv("SKYWATCHER_OCEAN_FETCH_TIMEOUT", "15"))
# Every open tab shares one upstream request per this many seconds. Values below
# 15 are raised to 15 to stay well inside the upstream limits.
CACHE_TTL_S = max(15.0, float(os.getenv("SKYWATCHER_OCEAN_CACHE_TTL_S", "30")))

# Upstream caps for callers without a token: 100 square degrees per area query,
# 20 area queries and 12 track requests per minute. We stop short of them.
MAX_AREA_SQ_DEG = 100.0
AREA_QUERIES_PER_MIN = 15
TRACK_REQUESTS_PER_MIN = 10
MAX_TRACK_HOURS = 168

# ── NOAA MarineCadastre (daily AIS archive; public) ──────────────────────────
MARINECADASTRE_BASE = os.getenv(
    "MARINECADASTRE_BASE", "https://noaaocm.blob.core.windows.net/ais"
).rstrip("/")
# Older years use other columns.
MARINECADASTRE_FIRST_YEAR = 2025
# One position is kept per vessel per this many minutes.
THIN_MINUTES = 5
MAX_IMPORT_DAYS = 31
# Refuse to start a day when the disk has less than this left.
MIN_FREE_BYTES = 500 * 1024 * 1024
