# ADR-0008: Watcher components, starting with OceanWatcher

- **Status:** Accepted
- **Date:** 2026-12-29
- **Supersedes:** the aggregate-only limit on maritime data in
  `reports/sensor_fusion_patch_readiness.md` ("Blocked / Adjusted"), for display
  inside this application only
- **Builds on:** [ADR-0003](0003-live-public-feed-map.md) (relaying a public feed),
  [ADR-0004](0004-shared-map-views.md) (views of one map; `/ocean` is the seventh)

## Context

The PITIRRE domain model has four domains: AIR, LAND, WATER and SPACE. The
application covers AIR, and SPACE in part. OceanWatcher was planned but had no
code: the maritime parts were an adapter, a schema and fusion helpers that nothing
fed. Two more components follow, for LAND and SPACE.

## Decision

1. **A component is a slice of the domain model** with its own package, API and
   page. `src/skywatcher/core/components.py` lists them:

   | Component | Domain path | Status |
   |---|---|---|
   | OceanWatcher | `WATER.MARITIME` | active, `src/skywatcher/ocean/`, `/ocean` |
   | LandWatcher | `LAND` | planned |
   | SpaceWatcher | `SPACE` | planned; Space-Track and Sky Finder stay where they are until it is |

   A planned component has no package, endpoint, page or navigation entry.
2. **Components do not import each other.** Each is a bucket in
   `src/skywatcher/core/module_boundaries.py` that may import Core only. CORRIM
   remains the one place where domains are combined.
3. **They share a record, not code.** A component maps its records into the PITIRRE
   observation envelope, so correlation needs nothing component-specific.
   `vessel_position` is the first such record that identifies a vessel;
   `maritime_baseline` stays historical and unchanged.
4. **They answer alike.** Routers that relay an outside feed use
   `server/backend/feed_envelope.py`: failures in-band with a fixed reason, details
   in the log only.
5. **Vessel identity stays in this application.** Names, MMSIs and tracks may be
   shown here. Only aggregates, such as counts per corridor and day, may go to the
   federation export. `operational_use_allowed` is always false, and the envelope
   adapter refuses a record without it.
6. **Live vessel data comes from Open Waters** and is not stored. **History comes
   from NOAA MarineCadastre**, imported by day on request into its own database, so
   its volume and the vessel identities in it stay out of the main one. The corridor
   lookup is passed in by the router, because `ocean` may import Core only.
   aisstream.io was rejected because it shuts down on 2026-12-31. AISHub was
   rejected because it needs a receiver of our own and bans redistribution from
   2027-01-01.
7. **No duplicate ownership.** Buoys, surf and marine alerts belong to
   `aguayluz-pr`.

## Consequences

- LandWatcher and SpaceWatcher start from a registry entry, a boundary bucket, an
  adapter and a router on the shared envelope.
- Open Waters is free for non-commercial use only and is run by volunteers. If the
  terms or the service change, a new provider replaces it behind the same contract.
- Three fusion defects were fixed before real data reaches them: a point was tested
  only against its nearest corridor centre and lost when it lay in another corridor;
  the overlap confidence could not fall below its own cutoff; and baselines compared
  totals without the time they cover.
