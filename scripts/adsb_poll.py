#!/usr/bin/env python3
"""RECORD LIVE AIRCRAFT POSITIONS

Automated replacement for the manual, quota-limited FR24 browser-export step
(scripts/fr24_harvest.py's 25 CSV/day cap). Writes to the adsb_state_vectors
table (schemas/adsb_state_vectors.sql, schemas/adsb_recorder.sql).

This does NOT replace the FR24 screenshot/OCR corpus or its reconstructed
flights/track_points tables — those remain the historical source. It adds a
live, automated feed alongside them.

Two ways to run:

    python scripts/adsb_poll.py --loop [--db PATH]
        Record until stopped (Ctrl+C), combining adsb.fi, OpenSky and adsb.lol
        over the monitored area. This is the recorder of the /live page, for a
        computer that stays on without the app open. Only one of them can record
        to a database at a time.

    python scripts/adsb_poll.py [--db PATH] [--bbox W S E N] [--provider NAME]
        One poll of one provider: opensky (default), adsbfi, adsblol.

Personal, non-commercial use: see docs/console/LIVE_AIRSPACE.md for each feed's
terms. No provider needs credentials.
"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
for _p in (_REPO_ROOT, _REPO_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from adsb import config  # noqa: E402
from adsb.collector import Collector, RecorderError  # noqa: E402
from adsb.providers import ProviderError, get_provider  # noqa: E402
from adsb.sink import persist_batch  # noqa: E402


def record_until_stopped(db_path: str | None) -> int:
    """Run the shared collector's recorder in the foreground."""

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    collector = Collector(db_path=Path(db_path) if db_path else None)
    try:
        collector.start_recording()
    except RecorderError as exc:
        print(f"adsb_poll: {exc}", file=sys.stderr)
        return 1
    print(f"adsb_poll: recording to {collector.db_path}; press Ctrl+C to stop", flush=True)
    while not stop.wait(300):
        status = collector.recorder_status()
        feeds = ", ".join(f"{f['id']} {f['state']}" for f in collector.feed_status())
        print(f"adsb_poll: {status['rows_written']} positions stored ({feeds})", flush=True)
    written = collector.recorder_status()["rows_written"]
    collector.shutdown()
    print(f"adsb_poll: stopped after {written} positions")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        default=None,
        help="SQLite DB path (default: SKYWATCHER_DB env / data/skywatcher.db)",
    )
    parser.add_argument(
        "--provider", default="opensky", help="for a single poll: opensky (default), adsbfi or adsblol"
    )
    parser.add_argument("--loop", action="store_true", help="record continuously from every feed until stopped")
    parser.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("WEST", "SOUTH", "EAST", "NORTH"),
        default=config.DEFAULT_BBOX,
        help="bbox to poll (default: Puerto Rico AOI envelope)",
    )
    args = parser.parse_args(argv)
    if args.loop:
        return record_until_stopped(args.db)

    try:
        provider = get_provider(args.provider)
        states = provider.fetch_states(list(args.bbox))
    except ProviderError as exc:
        print(f"adsb_poll: fetch failed: {exc}", file=sys.stderr)
        return 1

    result = persist_batch(states, db_path=args.db, source_ref=f"adsb-poll:{args.provider}")
    if not result["persisted"]:
        print(f"adsb_poll: persist failed: {result['errors']}", file=sys.stderr)
        return 1

    print(f"adsb_poll: wrote {result['n_written']} state vectors (batch_id={result['batch_id']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
