# skywatcher-pr — Airspace Intelligence Producer (PRII federation)

`skywatcher-pr` is the **airspace / aircraft-intelligence producer** for the Puerto Rico Integrated Intelligence (PRII) federation. It owns FlightRadar24 screenshot/track ingestion, airspace observation generation, aircraft-intelligence enrichment, and airspace export packages for [`thehub-pr`](https://github.com/jotaele44/thehub-pr).

> Skywatcher maps aircraft activity, missions, and airspace-infrastructure relationships. It does not allege wrongdoing.

> **Diagnostic-only surface (ADR 0001, Phase 2).** This repo's dashboard is a
> development and diagnostic tool for this producer only. The supported product
> surface for the PRII federation is the hub app
> (`thehub-pr/server/frontend`), which renders this producer's data alongside
> the other engines. See `thehub-pr/docs/adr/0001-federated-engines-single-hub.md`.

## Federation role

| Field | Value |
|---|---|
| Program id | `skywatcher-pr` |
| Federation role | `airspace_intelligence_node` |
| Parent hub | [`thehub-pr`](https://github.com/jotaele44/thehub-pr) |
| Active vector | `SKYWATCHER_AIRSPACE_AIRCRAFT_INTELLIGENCE` |
| Production status | `NON_PRODUCTION_DIAGNOSTIC` |

`federation.json` is the authority for this table and for live readiness
(`federation_readiness_gate`, currently `ready_for_hub_live_execution: false`). The
development contract at the end of this README describes where the work is heading; it
does not change the declared role or status.

Skywatcher is the active owner of the FR24 pipeline migrated out of `spiderweb-pr`. Spiderweb may retain spatial bridge/reference material, but FR24 ingestion and active airspace observation export belong here.

## Engine

| Module | Role |
|---|---|
| `aircraft_intelligence.py` | Callsign to aircraft profile lookup, operator/mission inference, reports |
| `ilap_airspace_bridge.py` | Infrastructure-Linked Airspace Profile bridge |
| `aasb_airspace_bridge.py` | Airspace-Asset Spatial Bridge |
| `prii_readiness_engine.py` | Operational readiness scoring/reporting |
| `gis_intelligence.py` | Puerto Rico infrastructure model and geodesy helpers |
| `fr24/` | FR24 screenshot inventory, segmentation, route extraction, review queue, event export |
| `src/skywatcher/fpim/craft_profile.py` | Per-craft profile builder (identity, home base, preferred LZs, schedule, recurring routes) |
| `src/skywatcher/query/` | Grounded query layer over craft profiles (deterministic engine + optional LLM) |
| `src/skywatcher/ocean/` | OceanWatcher: vessel position records, the live source and the NOAA history store behind `/ocean` ([docs/OCEAN_WATCHER.md](docs/OCEAN_WATCHER.md)) |
| `src/skywatcher/core/cameras/` | Sky Cameras: curated public PR live-camera catalog plus a moderated community contribution queue ([docs/SKY_CAMERAS.md](docs/SKY_CAMERAS.md)) |

The core is designed to run with stdlib-first dependencies. Optional geospatial layers are isolated behind separate requirements.

## Craft profiles & querying

Consolidate the corpus into continuously-enrichable per-craft profiles and query them
(structured or natural language) without inferring intent:

```bash
python scripts/build_craft_profiles.py                 # build profiles/craft/*.json + craft_profiles table
python scripts/skywatcher_query.py "schedule and home base for N5854Z"
python scripts/skywatcher_query.py --deterministic "what recurring routes are new?"
```

See [docs/CRAFT_PROFILES_AND_QUERY.md](docs/CRAFT_PROFILES_AND_QUERY.md) for the data
flow, confidence grading, and the `POST /api/query` endpoint.

## Live airspace map

The dashboard's **Live Airspace** page (`/live`) combines free ADS-B
networks on one map with the controls of the adsb.lol web map:
live aircraft, the U/H/T and L/O/K/M/P/I/R/F controls, the full layer menu
(Esri, OpenStreetMap, OpenFreeMap, NASA GIBS, FAA VFR/IFR charts, TFRs, Special Use
Airspace, NEXRAD, NOAA infrared/radar, RainViewer, openAIP, DWD RADOLAN and the
military airspace layers) and the aircraft sidebar. The map turns, tilts and
switches to 3D with aircraft at their altitude; every panel can be hidden; filters
cover altitude, speed, type, feed and a drawn area; and a timeline plays back your
own recording, or adsb.lol history where you have none. Aircraft
data comes from adsb.fi, OpenSky and adsb.lol through `/api/console/live/*`
(`server/backend/console/live_router.py`, `adsb/collector.py`); personal,
non-commercial use only. The page's **Data sources** panel shows each feed's health
and starts and stops the recorder, which stores positions in `data/skywatcher.db`.
Without the app, `python scripts/adsb_poll.py --loop` records the same way. The
openAIP overlay needs `OPENAIP_API_KEY` on the backend.

See [docs/console/LIVE_AIRSPACE.md](docs/console/LIVE_AIRSPACE.md) for the
function-by-function map and every data source, and
[ADR-0003](docs/adr/0003-live-public-feed-map.md),
[ADR-0005](docs/adr/0005-multi-feed-collector-and-recorder.md) and
[ADR-0006](docs/adr/0006-live-workstation-view.md) for the decisions.

## OceanWatcher (vessels)

The **OceanWatcher** page (`/ocean`) shows the last known positions of vessels
around Puerto Rico, their reported details and their recent tracks. Positions come
from [Open Waters](https://openwaters.io/ais/), a volunteer-run AIS aggregator that
is free for non-commercial use only, through `/api/ocean/*`
(`server/backend/ocean_router.py`, `src/skywatcher/ocean/`). Live positions are not
stored. **History** on the same page imports past days from NOAA's MarineCadastre
archive into `data/ocean.db` on this computer
(`server/backend/ocean_history_router.py`) and compares vessel counts per corridor.
Nothing is exported. A vessel that is not shown may still be there; it is not for
navigation.

See [docs/OCEAN_WATCHER.md](docs/OCEAN_WATCHER.md), and
[ADR-0008](docs/adr/ADR-0008-watcher-components.md) for how it and the later land
and space components fit together.

## One map, seven views

Live Airspace, the Interactive Console, OceanWatcher, Observations, Routes, PR
Airports and Aircraft Spatial Truth are views of one map that fills the window and stays alive
between them; the sidebar, filters, tables and tools are panels over it. The
console view switches that map to its offline basemap and makes no outside
request. Other pages keep the ordinary page layout. See
[ADR-0004](docs/adr/0004-shared-map-views.md).

## GIS viewer

The map's **GIS** toggle adds search (airport codes, names, coordinates), identify
(features at a point plus the municipio and the modelled zones and corridors that
contain it), polygon query with a UTC time range, export, time-in-area for ADS-B
tracks and a what-if zone. The what-if zone is always `HYPOTHESIS` and never saved;
the committed observations are synthetic, and ADS-B and RLSM layers are empty
without their databases. See [docs/GIS_VIEWER_API.md](docs/GIS_VIEWER_API.md) for the
layers, the `/api/gis/*` endpoints and their contracts.

## FR24 ingest subsystem

The migrated FlightRadar24 screenshot-processing pipeline lives in `fr24/`.

| Module | Role |
|---|---|
| `fr24/screenshot_inventory.py` | Directory scan, SHA-256 hashing, corrupt/duplicate detection |
| `fr24/ui_segmenter.py` | Segments FR24 UI regions |
| `fr24/route_extractor.py` | Extracts route polylines |
| `fr24/manual_review_queue.py` | SQLite-backed queue for low-quality items |
| `fr24/event_export.py` | Converts inventory/routes into observation tables |

The legacy direct-provider CLI still runs the pipeline locally:

```bash
python scripts/fr24_vision_ingest.py
```

It is deprecated for production under TheHub ADR 0006 (see `federation.json`,
`ai_imagery_boundary`): external imagery acquisition and production model execution
move to TheHub. The CLI is retained until the migration gates pass; the aviation
extraction schema and RLSM adapter stay in this repo.

### RLSM screenshot extraction

The screenshot corpus (OCR → aircraft → place labels → map icons → exports) runs from a
single resumable command:

```bash
./run-rlsm.sh              # everything; --dry-run first to check preflight
./run-rlsm.sh --status     # what is done, what is pending
```

Point `data/FR24_baseline` at the corpus first (a symlink is fine — preflight prints the
exact command if it is missing). Full runbook: `data/rlsm/HANDOFF.md`.

Geocoding uses the tracked GNIS GeoPackage at
`data/reference/Gazetteer_PR_GNIS.gpkg` plus any existing RLSM `geo_anchors`.
The ignored legacy `data/places.geojson` file is not required.

## SATIM engine protocol interface

SATIM can run against a new manifest, directory, or zip bundle through the repo-native protocol runner:

```bash
python -m fr24.satim_engine run \
  --manifest path/to/satim_manifest.yaml \
  --output reports/satim/runs/<run_id>
```

Autodetect mode accepts a directory or zip with standard SATIM names:

```bash
python -m fr24.satim_engine run \
  --input path/to/input_dir_or_zip \
  --output reports/satim/runs/<run_id>
```

The protocol emits `resolved_manifest.json`, per-layer reports under `layers/`, merged `calibration_report.json`, `legacy_readiness.json`, `provenance.json`, and `run_summary.json`. L1-L3 are required base layers. L4-L5 are advisory layers and become recommended next actions when missing.

See `docs/SATIM_ENGINE_PROTOCOL_INTERFACE.md` for the manifest contract and run-bundle layout.

> Note: the repo-native runner above (`python -m fr24.satim_engine`) is distinct
> from the standalone packaged engine under `tools/satim_engine/` (installed with
> `pip install -e '.[dev]'`, exposing the `satim` console script), which is what
> `satim-engine-ci.yml` builds and exercises. Use the repo-native runner for
> in-tree runs; the packaged `satim` CLI is the distributable interface.

## Federation export contract

Skywatcher emits airspace observation packages validated against:

```text
schemas/airspace_observation.schema.json
schemas/airspace_export_manifest.schema.json
```

Synthetic package validation:

```bash
python scripts/validate_airspace_export.py exports/examples/synthetic_airspace_package --mode test
python scripts/validate_airspace_export.py exports/examples/synthetic_airspace_package --mode production
```

Production-mode validation rejects synthetic rows. Current live-execution blockers should remain explicit until non-synthetic observations are loaded and exported.

`scripts/federation_export.py` projects an airspace package onto thehub-pr's
canonical streams: `exports/federation/{sources,entities,relationships,observations,alerts,source_monitors}.jsonl`
(each written when it has rows) plus a `manifest.json` that validates against the
vendored `schemas/federation_export_manifest.schema.json`.
`source_monitors.jsonl` (thehub-pr ADR 0013) has one row per source in
`registry/source_registry.yaml`, with when it last succeeded and how that is known:
the newest `retrieved_at` among the exported package's non-synthetic FR24 screenshot
sources (`fr24_exports`), or a run receipt in a committed `data/source_run_state.json`
when one exists, whichever is more recent. Every other source is reported as not
recorded (`tests/test_federation_source_monitors.py`).

## Optional GEBCO terrain layer

```bash
uv sync --extra geo
```

`gebco/` is optional and tests should self-skip when geospatial dependencies are absent.

## Develop

Requires **Python 3.10+** (CI tests 3.10–3.12). This is a flat-layout
application — modules run in place, nothing is pip-installed as a package.
Dependencies live in `pyproject.toml` as extras (`adsb`, `dev`, `fr24`, `geo`,
`imagery`), resolved and locked with `uv` (`uv.lock`). The double-click
desktop wrapper's deps are the federation-templated `requirements-desktop.txt`
instead (see `desktop/README.md`).

Install the same dependency set CI uses (`.github/workflows/ci.yml`) — the dev
extra plus `httpx` and the backend requirements the tests import. The shared
prii-* libraries resolve via a pinned git+https reference in
`[tool.uv.sources]` — no thehub-pr sibling checkout needed:

```bash
uv sync --extra dev
uv pip install httpx -r server/backend/requirements.txt
uv run pytest -q
uv run python scripts/validate_airspace_export.py exports/examples/synthetic_airspace_package --mode test
```

Type checking is gated by ratchet rather than by a clean run. `mypy` (in the
`lint` job) and the frontend's `tsc` (in the `frontend` job) each have an
error-count ceiling in `configs/quality_ceilings.json`; CI fails when a change
adds errors. Run the same checks locally with:

```bash
python3 scripts/check_error_ceiling.py mypy -- uv run python -m mypy
(cd frontend && python3 ../scripts/check_error_ceiling.py tsc -- npx tsc -p ./jsconfig.json)
```

When you fix errors, lower the ceiling to the new count in the same change.

## Provenance

- Engine extracted from the Spiderweb airspace implementation branch.
- FR24 ingest migrated from `spiderweb-pr` into `fr24/`.
- Export contract salvaged from the retired airspace tooling path.

<!-- PROJECT-OPERATING-CONTRACT:START -->
## Current development and certification contract

Skywatcher is the federation SKY-DOMAIN ANALYSIS plane: aviation, aircraft identity/history, orbital objects, astronomy, reentry/meteor/solar/lunar context, observational media, and historical SKY PLAYBACK. The Master Flight Log remains the flight-history authority; derived features link to it rather than duplicating flights.

**Identity rules:** registration is not airframe identity. Preserve temporal registration, ownership/operator/configuration relationships and full candidate sets; never merge from name/registration/proximity alone. Orbital/object identity must retain authoritative IDs and source epochs. Source manifestations, trajectory points, observation media, telescope/adapter outputs, and external ephemerides require provenance and explicit freshness/version context.

**Current vector:** close SAC and orbital/source-family gates, full Space-Track integration, aircraft identity/history, observational-media adapters including DWARF3-class inputs, Spiderweb terrain/horizon consumption, and current desktop+iPhone/native evidence. Certification is bounded to frozen source/data/runtime manifestations; code/test success does not prove live-source or physical-device certification.
<!-- PROJECT-OPERATING-CONTRACT:END -->
