"""
ADS-B feeds — configuration.

Env-driven configuration for the automated aircraft-state-vector poll.
Mirrors ``imagery/config.py``'s convention: load ``.env`` if present, then
read ``os.getenv`` with safe defaults. No credentials are ever hard-coded
here; provider secrets come from the environment only.
"""

import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - dotenv optional
    pass

# ── Base directories ─────────────────────────────────────────────────────────
BASE_DIR = Path(os.getenv("ADSB_BASE_DIR", Path(__file__).resolve().parent.parent))

# ── Puerto Rico AOI envelope ─────────────────────────────────────────────────
# Same envelope as imagery/config.py (both repos are PR-focused). bbox order
# here is (west, south, east, north), matching imagery/geo.py's convention;
# OpenSkyProvider translates to the OpenSky (min_lat, max_lat, min_lon,
# max_lon) order at the call site.
PR_LON_MIN = float(os.getenv("ADSB_PR_LON_MIN", "-68.2"))
PR_LON_MAX = float(os.getenv("ADSB_PR_LON_MAX", "-65.1"))
PR_LAT_MIN = float(os.getenv("ADSB_PR_LAT_MIN", "17.8"))
PR_LAT_MAX = float(os.getenv("ADSB_PR_LAT_MAX", "18.7"))
DEFAULT_BBOX = [PR_LON_MIN, PR_LAT_MIN, PR_LON_MAX, PR_LAT_MAX]

# ── Fetch settings ───────────────────────────────────────────────────────────
FETCH_TIMEOUT_S = int(os.getenv("ADSB_FETCH_TIMEOUT", "30"))
# One live poll; short, because the next poll follows within seconds.
LIVE_TIMEOUT_S = float(os.getenv("ADSB_LIVE_TIMEOUT", "10"))
# Mirrors imagery/config.py's FETCH_RETRIES: total attempts, not extra retries.
FETCH_RETRIES = int(os.getenv("ADSB_FETCH_RETRIES", "3"))

# Sent to every feed. Generic on purpose: it names no person or repository.
ADSB_USER_AGENT = os.getenv("ADSB_USER_AGENT", "adsb-workstation/1.0")

# ── Monitored area (the collector's circle; see adsb/collector.py) ───────────
AREA_LAT = float(os.getenv("ADSB_AREA_LAT", "18.25"))
AREA_LON = float(os.getenv("ADSB_AREA_LON", "-66.65"))
# 250 NM is the most that adsb.fi and adsb.lol answer in one request.
AREA_RADIUS_NM = min(250.0, float(os.getenv("ADSB_AREA_RADIUS_NM", "250")))

# ── Collector and recorder ───────────────────────────────────────────────────
CACHE_DIR = Path(os.getenv("ADSB_CACHE_DIR", BASE_DIR / "data" / "cache" / "adsb"))



def recorder_autostart() -> bool:
    """Whether recording starts together with the backend.

    ``ADSB_COLLECTOR_AUTOSTART=1`` starts it, ``0`` never does; unset, it starts
    only in an Operator session of the desktop app. A Guest session never records.
    Read when asked, because the desktop app sets both variables at launch.
    """

    mode = os.getenv("PRII_ACCESS_MODE", "").strip().lower()
    choice = os.getenv("ADSB_COLLECTOR_AUTOSTART", "").strip()
    if mode == "guest" or choice == "0":
        return False
    return choice == "1" or mode == "operator"


# ── Retention ─────────────────────────────────────────────────────────────────
# adsb_state_vectors is append-only by design (see schemas/adsb_state_vectors.sql)
# — no row is ever updated in place. This bounds long-term growth instead: each
# persist_batch() call prunes rows older than RETENTION_DAYS. 0 disables pruning.
RETENTION_DAYS = int(os.getenv("ADSB_RETENTION_DAYS", "30"))

# ── OpenSky Network (OAuth2 client credentials; blank = anonymous access) ────
OPENSKY_CLIENT_ID = os.getenv("OPENSKY_CLIENT_ID", "")
OPENSKY_CLIENT_SECRET = os.getenv("OPENSKY_CLIENT_SECRET", "")
OPENSKY_API_BASE = os.getenv("OPENSKY_API_BASE", "https://opensky-network.org/api").rstrip("/")
OPENSKY_TOKEN_URL = os.getenv(
    "OPENSKY_TOKEN_URL",
    "https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token",
)

# ── adsb.fi (keyless; personal non-commercial use, credit with a link) ───────
ADSBFI_API_BASE = os.getenv("ADSBFI_API_BASE", "https://opendata.adsb.fi/api").rstrip("/")

# ── FlyItalyADSB (free key; off while blank) ─────────────────────────────────
FLYITALYADSB_API_KEY = os.getenv("FLYITALYADSB_API_KEY", "").strip()
FLYITALYADSB_API_BASE = os.getenv(
    "FLYITALYADSB_API_BASE", "https://api.flyitalyadsb.com/api/aircraft/v2"
).rstrip("/")

# ── Route and airframe lookups (keyless) ─────────────────────────────────────
ADSBDB_API_BASE = os.getenv("ADSBDB_API_BASE", "https://api.adsbdb.com/v0").rstrip("/")
HEXDB_API_BASE = os.getenv("HEXDB_API_BASE", "https://hexdb.io/api/v1").rstrip("/")

# ── adsb.lol (keyless public aggregator, ODbL-1.0 data) ──────────────────────
# api.adsb.lol is the documented public REST API (https://api.adsb.lol/docs).
# The site base serves the static trace and replay (globe_history) files that
# the adsb.lol web map itself reads. The web map's internal ``re-api`` endpoint
# sits behind a bot-verification challenge and is deliberately NOT used.
ADSBLOL_API_BASE = os.getenv("ADSBLOL_API_BASE", "https://api.adsb.lol").rstrip("/")
ADSBLOL_SITE_BASE = os.getenv("ADSBLOL_SITE_BASE", "https://adsb.lol").rstrip("/")
ADSBLOL_USER_AGENT = os.getenv(
    "ADSBLOL_USER_AGENT", "skywatcher-pr/0.1 (+https://github.com/jotaele44/skywatcher-pr)"
)
# api.adsb.lol caps /v2/point radius at 250 NM.
ADSBLOL_MAX_RADIUS_NM = float(os.getenv("ADSBLOL_MAX_RADIUS_NM", "250"))
# Requests per 24 h and address, measured from its x-ratelimit headers.
ADSBLOL_DAILY_LIMIT = int(os.getenv("ADSBLOL_DAILY_LIMIT", "500"))
# Identical upstream requests inside this window are served from memory so
# several open browser tabs do not multiply load on the community service.
ADSBLOL_CACHE_TTL_S = float(os.getenv("ADSBLOL_CACHE_TTL_S", "2"))
# Completed replay (heatmap) chunks are immutable; cache them on disk.
ADSBLOL_CACHE_DIR = Path(os.getenv("ADSBLOL_CACHE_DIR", BASE_DIR / "data" / "cache" / "adsblol"))

# ── Sink ──────────────────────────────────────────────────────────────────────
# Written through src/skywatcher/fr24/database.py's connect()/migration
# machinery, same DB-path precedence as the rest of the FR24 pipeline.
SKYWATCHER_DB = os.getenv("SKYWATCHER_DB", "")
