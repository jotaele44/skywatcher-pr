#!/usr/bin/env python3
"""COMPARE WHAT EACH LIVE ADS-B FEED SEES OVER THE MONITORED AREA

Asks every configured feed for the same area a few times and reports, per feed:
how many aircraft it saw, how many no other feed saw, how many were below
10,000 ft (where volunteer coverage is thinnest) and how old its positions were.
This decides whether an optional feed earns its place.

    python scripts/adsb_coverage.py [--samples 6] [--interval 60] [--json PATH]

It spends the normal allowances (OpenSky: 2 of 400 credits per sample; adsb.lol:
1 of 500 requests) and stores no positions. One run describes one moment: repeat
it at different times of day before drawing a conclusion.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from adsb import config  # noqa: E402
from adsb.collector import area_bbox, default_feeds  # noqa: E402
from adsb.providers.base import AdsbProvider, ProviderError  # noqa: E402
from adsb.providers.readsb_v2 import haversine_nm  # noqa: E402


def sample(providers: list[AdsbProvider]) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, str]]:
    """``{feed: {hex: record}}`` for the feeds that answered, and why the others did not."""

    bbox = area_bbox(config.AREA_LAT, config.AREA_LON, config.AREA_RADIUS_NM)
    seen: dict[str, dict[str, dict[str, Any]]] = {}
    failed: dict[str, str] = {}
    for provider in providers:
        try:
            aircraft = provider.fetch_area(bbox)["aircraft"]
        except ProviderError as exc:
            failed[provider.name] = " ".join(str(exc).split())
            continue
        seen[provider.name] = {
            ac["hex"]: ac
            for ac in aircraft
            if haversine_nm(config.AREA_LAT, config.AREA_LON, ac["lat"], ac["lon"]) <= config.AREA_RADIUS_NM
        }
    return seen, failed


def summarize(samples: list[dict[str, dict[str, dict[str, Any]]]]) -> list[dict[str, Any]]:
    """Per-feed averages over the samples in which that feed answered."""

    rows = []
    for name in sorted({name for seen in samples for name in seen}):
        counts, only, low, ages, shares = [], [], [], [], []
        for seen in samples:
            if name not in seen:
                continue
            mine = seen[name]
            others = {hex_id for other, records in seen.items() if other != name for hex_id in records}
            union = others | set(mine)
            counts.append(len(mine))
            if len(seen) > 1:
                only.append(len(set(mine) - others))
            shares.append(100 * len(mine) / len(union) if union else 0.0)
            low.extend(
                ac["alt_baro"] == "ground" or ac["alt_baro"] < 10_000 for ac in mine.values() if ac.get("alt_baro") is not None
            )
            ages.extend(ac["seen_pos"] for ac in mine.values() if isinstance(ac.get("seen_pos"), (int, float)))
        rows.append(
            {
                "feed": name,
                "samples": len(counts),
                "aircraft_mean": round(statistics.mean(counts), 1),
                "share_of_all_pct": round(statistics.mean(shares), 1),
                "only_here_mean": round(statistics.mean(only), 1) if only else None,
                "below_10000ft_pct": round(100 * sum(low) / len(low), 1) if low else None,
                "median_position_age_s": round(statistics.median(ages), 1) if ages else None,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the live ADS-B feeds over the monitored area")
    parser.add_argument("--samples", type=int, default=6)
    parser.add_argument("--interval", type=float, default=60, help="seconds between samples (at least 10)")
    parser.add_argument("--json", type=Path, default=None, help="also write the result to this file")
    args = parser.parse_args(argv)

    providers = [feed.provider for feed in default_feeds()]
    samples: list[dict[str, dict[str, dict[str, Any]]]] = []
    failures: dict[str, str] = {}
    for index in range(max(1, args.samples)):
        if index:
            time.sleep(max(10.0, args.interval))
        seen, failed = sample(providers)
        samples.append(seen)
        failures.update(failed)
        print(f"sample {index + 1}: " + ", ".join(f"{name} {len(records)}" for name, records in seen.items()), flush=True)

    rows = summarize(samples)
    print(f"\nWithin {config.AREA_RADIUS_NM:g} NM of {config.AREA_LAT}, {config.AREA_LON}:")
    print(f"{'feed':<14}{'aircraft':>9}{'share %':>9}{'only here':>11}{'<10,000 ft %':>14}{'age s':>7}")
    for row in rows:
        cells = [row["aircraft_mean"], row["share_of_all_pct"], row["only_here_mean"], row["below_10000ft_pct"], row["median_position_age_s"]]
        text = ["n/a" if cell is None else str(cell) for cell in cells]
        print(f"{row['feed']:<14}{text[0]:>9}{text[1]:>9}{text[2]:>11}{text[3]:>14}{text[4]:>7}")
    for name, reason in failures.items():
        print(f"{name}: no answer at least once ({reason})")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"feeds": rows, "failures": failures, "samples": len(samples)}, indent=2), encoding="utf-8")
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
