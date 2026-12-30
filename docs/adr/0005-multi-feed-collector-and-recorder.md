# ADR-0005: Several ADS-B feeds, one collector, and a recorder

- **Status:** Accepted
- **Amends:** [ADR-0003](0003-live-public-feed-map.md), points 2 (adsb.lol as the only aircraft feed) and 6 (nothing on `/live` is persisted)
- **Production UI owner:** `thehub-pr` (unchanged)

## Context

A review on 2026-12-29 measured `/live` as built:

- adsb.lol allows 500 requests a day per address. The page polled every 5 s in
  every tab, so one tab spent the day's allowance in about 42 minutes.
- Around Puerto Rico adsb.lol is the thinner feed. In three samples within 250 NM,
  adsb.fi reported 118-119 aircraft and adsb.lol 38-39, with none that adsb.fi
  lacked.
- The scheduled poller wrote to a CI cache that the application never read.
- Recorded tracks were read in address order up to 200,000 rows, so a larger
  database would have dropped US aircraft (addresses starting with `a`) silently.

## Decision

1. adsb.fi is the main feed, OpenSky the second network, adsb.lol the backup and
   the source of traces and replay. FlyItalyADSB is available with a key.
2. One collector per backend polls them. Tabs and the recorder read its result.
3. Every feed has an allowance counted on disk and a minimum interval. Failover
   never spends more than the rest of the day allows.
4. The newest position wins; positions are never averaged. Each record names its
   feeds, and disagreement is shown.
5. The operator can record from the page, or with `scripts/adsb_poll.py --loop`.
   In the desktop app it starts with an Operator session, which a Launch Pad option
   turns off; elsewhere it is off until started. A Guest session cannot record.
   Rows are thinned, kept 30 days, and accompanied by a log of when each feed was
   answering.
6. Live-feed data is for personal, non-commercial use. Stored rows carry their
   licence and `scripts/federation_export.py` refuses them.
7. The scheduled CI poll is removed; the workflow stays for manual runs.

## Consequences

- `/live` shows about three times the aircraft, for as long as it is open.
- `data/skywatcher.db` grows by up to about 100 MB a day while recording. The Sources panel shows its size.
- The feeds' terms bind anyone who runs this. Commercial use needs other feeds.
- No feed proves absence. The page says so, and the log separates "nobody
  watching" from "nothing seen".

Details: [docs/console/LIVE_AIRSPACE.md](../console/LIVE_AIRSPACE.md).
