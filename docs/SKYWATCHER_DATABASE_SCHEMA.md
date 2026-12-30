# Skywatcher FR24 Database Schema

**Schema version:** 5 (migrations `0001`–`0005`, below).
**DDL:** `schemas/database_schema.sql` (0001), `schemas/adsb_state_vectors.sql` (0002),
`schemas/flight_corpus.sql` (0003), `schemas/imported_tracks.sql` (0004),
`schemas/adsb_recorder.sql` (0005).
**Access/init:** `src/skywatcher/fr24/database.py`, `database_migrations.py`,
`scripts/init_database.py`, CLI `run_all.py --init-db`.

## Configuration precedence
- DB path: `--db PATH` → `SKYWATCHER_DB` → `./data/skywatcher.db`

## Initializer guarantees
Deterministic · idempotent · transactional (per-migration) · migration-aware ·
`schema_version`-tracked · foreign-keys ON · safe (never overwrites data;
all DDL `IF NOT EXISTS`) · validation-only mode (`--validate`) · explicit errors ·
tested with temporary databases only. **No operational `skywatcher.db` is
produced by this task.**

## Base tables (migration 0001, 10)
| # | Table | Purpose | Key columns |
|---|---|---|---|
| 1 | `schema_version` | migration ledger (append-only) | `version` PK, `applied_at` |
| 2 | `ingestion_batches` | one row per ingest run (append-only) | `batch_id` PK, `status`, `source_ref` |
| 3 | `screenshots` | one row per unique image | `screenshot_id` PK, `sha256` UNIQUE NOT NULL |
| 4 | `ocr_observations` | append-only raw OCR (immutable `raw_text`) | FK `screenshot_id`, `confidence_mean`, `parser_version` |
| 5 | `aircraft` | canonical aircraft identity | `registration` partial-unique, `identity_status` |
| 6 | `flights` | reconstructed flights | `flight_id` PK, gated `mission_status`, `coordinate_method` (widened), `review_status` |
| 7 | `flight_screenshots` | flight↔screenshot junction | UNIQUE(`flight_id`,`screenshot_id`) |
| 8 | `track_points` | ordered geo points | FK `flight_id`, `coordinate_method`+`coordinate_confidence` |
| 9 | `anomalies` | derived anomaly flags | `severity` CHECK, `review_status` |
| 10 | `processing_failures` | structured error accounting (append-only) | `stage`, `reason`, `occurred_at` |

## Later migrations
| Migration | Tables | Purpose |
|---|---|---|
| `0002` | `adsb_state_vectors` | Positions reported by live ADS-B feeds (`adsb/sink.py`), apart from the screenshot tables. |
| `0003` | `flight_corpus_snapshots`, `flight_corpus_snapshot_sources`, `flight_corpus_records`, `flight_source_manifestations` | Flight corpus ledger: Flight Archive snapshots and their source manifestations, distinct from the reconstructed `flights` (`src/skywatcher/fr24/flight_corpus.py`). |
| `0004` | `imported_track_sources`, `imported_track_source_blobs`, `imported_tracks`, `imported_track_points`, `imported_track_corpus_candidates` | Imported CSV/KML/KMZ/GPX track files (`src/skywatcher/fr24/track_imports.py`, parsed by `src/skywatcher/fpim/track_files.py`). |
| `0005` | `adsb_collection_log`; new columns on `adsb_state_vectors` | ADS-B recorder (`adsb/collector.py`): when each feed was answering; per position, how it was measured, registration, type, military flag, reporting feeds and licence. |

Migration `0004` keeps imported tracks apart from the screenshot `flights` /
`track_points` tables, whose `coordinate_method` covers screenshot geometry only.
One `imported_track_sources` row per distinct upload (`source_sha256` UNIQUE),
with its parser version, CRS and CRS basis (`format_spec` for KML/KMZ/GPX,
`assumed_decimal_degrees` for CSV) and diagnostics; the original bytes sit in
`imported_track_source_blobs` so listing never reads them. Each track keeps its
raw identity fields, `time_basis` (`timestamped`/`partial`/`none`) and at least
two points (CHECK); each point keeps its raw altitude, unit (`m`/`ft`/`unknown`)
and raw and normalized UTC time. `imported_track_corpus_candidates` holds derived
links to `flight_corpus_records` (basis `source_sha256`, `source_filename` or
`callsign_time_overlap`; status `candidate` or `conflicting`, never bound); it is
recomputed by `refresh_corpus_candidates` and never writes to the corpus tables.

Migration `0005` adds nullable columns, so rows from an earlier poller stay valid.
It indexes positions by aircraft and time and drops two indexes nothing used. In
`adsb_collection_log` one row is one unbroken stretch of a feed (or `recorder`)
being `up` or `down`. A time with no `up` row was not watched, which is different
from no aircraft. Recorded positions are personal-use data: the federation export
refuses them.

## Preserved invariants
SHA-256 provenance (`screenshots.sha256`) · UTC timestamps · source references ·
OCR confidence · coordinate method + confidence (widened enum, contradiction C5) ·
parser version · review status · append-only ingestion history · explicit foreign
keys (`PRAGMA foreign_keys=ON`) · indexes + uniqueness constraints.

## Reconciliation
Merges the two previously divergent schemas — RLSM `data/rlsm/schema.sql`
(INTEGER-PK `screenshots` + `sha256 UNIQUE`) and the ad-hoc FlightDatabase tables
(TEXT-sha256-PK `screenshots`, `flights`, `track_points`, `aircraft_profiles`) —
adopting the RLSM `screenshots` base and folding FlightDatabase columns into
`flights`/`track_points`/`aircraft`.
