# Skywatcher imagery ecosystem registry

<!-- Generated from configs/imagery_ecosystem_registry_v0_1.json by skywatcher.core.imagery_ecosystem.render_markdown. Edit the JSON, then regenerate. -->

Every module, script, skill, service and GUI surface in skywatcher-pr that acquires, reads, analyses, calibrates, correlates or exports satellite, aerial or map-screenshot imagery, organised by owning grouping and pipeline stage, with the reorganization plan for each. Groupings that own boundary-manifest buckets must agree with src/skywatcher/core/module_boundaries.py.

Schema: `schemas/imagery_ecosystem_registry_v0_1.schema.json`. What each SATIM visual element requires: [SATIM VAE capability catalog](SATIM_VAE_CAPABILITY_CATALOG.md).

## Groupings

| Grouping | Role | Boundary bucket | Spec | Components |
|---|---|---|---|---:|
| **Core** (`CORE`) | Shared primitives, reference registries and boundary governance. Importable by everyone. | `core` | [`docs/MODULE_SPEC_CORE.md`](MODULE_SPEC_CORE.md) | 4 |
| **Imagery acquisition** (`IMAGERY_ACQUISITION`) | Fetching satellite tiles from external providers. | — | [`imagery/README.md`](../imagery/README.md) | 2 |
| **Terrain reference** (`TERRAIN_REFERENCE`) | Bathymetry and terrain derivatives used as reference, not evidence. | — | — | 1 |
| **FR24 ingest** (`FR24_INGEST`) | Screenshot custody, corpus operations, review and export: the integration tier around RLSM and FPIM. | `fr24_ingest` | [`docs/ADR_SKYWATCHER_MODULE_BOUNDARIES.md`](ADR_SKYWATCHER_MODULE_BOUNDARIES.md) | 12 |
| **RLSM (Restricted/Lossless Screenshot Mining)** (`RLSM`) | Reads screen state from map-app screenshots: UI, zones, OCR, labels, icons, aircraft markers and georeference. | `rlsm` | [`docs/MODULE_SPEC_RLSM.md`](MODULE_SPEC_RLSM.md) | 14 |
| **SATIM** (`SATIM`) | Satellite/screenshot imagery visual analysis: ground features and imagery artifacts. | `satim` | [`docs/MODULE_SPEC_SATIM.md`](MODULE_SPEC_SATIM.md) | 16 |
| **FPIM** (`FPIM`) | Flight path and behaviour context: tracks, fusion and POI tracing. | `fpim` | [`docs/MODULE_SPEC_FPIM.md`](MODULE_SPEC_FPIM.md) | 4 |
| **CORRIM** (`CORRIM`) | The only grouping that combines SATIM and FPIM outputs. | `corrim` | [`docs/MODULE_SPEC_CORRIM.md`](MODULE_SPEC_CORRIM.md) | 2 |
| **AI imagery (ADR 0006)** (`AI_IMAGERY`) | Provider-neutral model-vision lanes run beside deterministic extraction. | — | — | 2 |
| **Attribution** (`ATTRIBUTION`) | POI identity and operator attribution: the external identity-binding boundary. | — | — | 1 |
| **Legacy** (`LEGACY`) | Quarantined mixed-domain surfaces awaiting retirement. | `legacy` | [`docs/ADR_SKYWATCHER_MODULE_BOUNDARIES.md`](ADR_SKYWATCHER_MODULE_BOUNDARIES.md) | 1 |

## Pipeline stages

| # | Stage | What happens |
|---:|---|---|
| 1 | **Acquire** (`ACQUIRE`) | Obtain imagery or screenshots from providers, devices or exports. |
| 2 | **Custody** (`CUSTODY`) | Hash, identify, deduplicate, inventory and reconcile sources; nothing is analysed yet. |
| 3 | **Screen parse** (`SCREEN_PARSE`) | Read screen state: UI chrome, zones, OCR text, icons, aircraft markers (RLSM). |
| 4 | **Georeference** (`GEOREFERENCE`) | Tie pixels to ground through labels, anchors, control points and terrain. |
| 5 | **Visual analysis** (`VISUAL_ANALYSIS`) | Identify ground features and imagery artifacts in pixels (SATIM). |
| 6 | **Flight context** (`FLIGHT_CONTEXT`) | Extract and fuse flight tracks and trace POIs along them (FPIM). |
| 7 | **Correlate** (`CORRELATE`) | Combine imagery findings with flight context, then bind identity outside SATIM (CORRIM, attribution). |
| 8 | **Calibrate and validate** (`CALIBRATE_VALIDATE`) | Calibrate thresholds, benchmark against gold data, certify pipelines. |
| 9 | **Review and export** (`REVIEW_EXPORT`) | Human review, GUI surfaces, exports and federation handoff. |

## Workflows

### WF-01 FR24 screenshot corpus mining

Turn the screenshot corpus into OCR observations, aircraft, place labels, icons and georeferenced spatial truth.

1. **Acquire**: ECO-ING-09 Screenshot harvest and intake CLIs
1. **Custody**: ECO-ING-01 Screenshot source, identity and metadata, ECO-RLSM-10 Corpus source, coverage and search, ECO-RLSM-13 Corpus operations CLIs
1. **Screen parse**: ECO-RLSM-01 UI segmentation, zones and frame state, ECO-RLSM-02 Corpus OCR runners, ECO-RLSM-03 FR24 panel OCR probe, parse and fusion, ECO-RLSM-04 Structured extractors and provenance, ECO-RLSM-05 Map and GUI icons, ECO-RLSM-06 Aircraft markers, ECO-RLSM-11 OCR recovery passes, ECO-RLSM-12 Unlabeled POI and icon passes
1. **Georeference**: ECO-RLSM-07 Place labels, gazetteer and anchors, ECO-RLSM-08 Georeference and spatial truth
1. **Calibrate and validate**: ECO-RLSM-09 Screenshot-intelligence pipeline and certification
1. **Review and export**: ECO-RLSM-09 Screenshot-intelligence pipeline and certification, ECO-ING-08 Review queues, dashboards and temporal waves

- Entry points: `./run-rlsm.sh`, `./run-rlsm.sh --status`
- GUI capabilities: `rlsm-municipality-reference`, `fr24-poi-icon-registry`
- Docs: `docs/RLSM_AIRCRAFT_SPATIAL_TRUTH.md`, `docs/MODULE_SPEC_RLSM.md`

### WF-02 Operator screenshot upload

An operator uploads screenshots; jobs certify them, RLSM extracts fields and the results go to review and MFL projection.

1. **Custody**: ECO-ING-01 Screenshot source, identity and metadata, ECO-ING-02 Operator screenshot intake
1. **Screen parse**: ECO-ING-02 Operator screenshot intake, ECO-ING-03 OCR abstraction and telemetry parsing
1. **Review and export**: ECO-ING-06 Observation projection and federation export

- Entry points: `POST /api/screenshot-runs (FR24 Intake page)`
- GUI capabilities: `screenshot-to-mfl-intake`
- Docs: `docs/SCREENSHOT_TO_MFL_INTEGRATION_v0_1.md`

### WF-03 Agent screenshot staging (skills)

Claude skills stage screenshot evidence and run the FR24 image-analysis orchestration in triage, standard or forensic mode.

1. **Custody**: ECO-ING-11 Screenshot-to-MFL skill
1. **Screen parse**: ECO-ING-10 FR24 image-analysis skill
1. **Visual analysis**: ECO-ING-10 FR24 image-analysis skill
1. **Review and export**: ECO-ING-10 FR24 image-analysis skill, ECO-ING-06 Observation projection and federation export

- Entry points: `python -m fr24_image_skill`
- Docs: `docs/FR24_IMAGE_ANALYSIS_SKILL_v0_1.md`

### WF-04 Satellite imagery fetch and compare

Fetch provider tiles over MCP, cache and manifest them, and hand comparisons to SATIM temporal change.

1. **Acquire**: ECO-ACQ-02 Imagery providers, ECO-ACQ-01 Imagery MCP server
1. **Custody**: ECO-ACQ-01 Imagery MCP server
1. **Visual analysis**: ECO-SAT-06 Feature scoring engines

- Entry points: `imagery MCP server: fetch_imagery`
- Docs: `imagery/README.md`

### WF-05 SATIM visual analysis

Mask UI, adjudicate artifacts, then identify ground features: landscape morphology, dirt paths and scored feature families.

1. **Screen parse**: ECO-RLSM-01 UI segmentation, zones and frame state
1. **Visual analysis**: ECO-SAT-07 Artifact, seam and geometry filters, ECO-SAT-02 Artifact assessment protocol, ECO-SAT-03 Landscape morphology, ECO-SAT-04 Dirt-path tracer, ECO-SAT-06 Feature scoring engines, ECO-SAT-10 Engine protocol runner, ECO-SAT-16 Scene sweep
1. **Review and export**: ECO-SAT-04 Dirt-path tracer, ECO-SAT-05 Provisional signal adapter

- Entry points: `POST /api/satim/dirt-paths (Dirt-Path Tracer page)`, `python -m skywatcher.satim.landscape`, `python scripts/classify_satim_artifacts.py`
- GUI capabilities: `satim-dirt-path-tracing`, `satim-vae-capability-catalog`
- Docs: `docs/MODULE_SPEC_SATIM.md`, `docs/SATIM_VAE_CAPABILITY_CATALOG.md`

### WF-06 SATIM calibration program

Harvest labels, fit and validate calibration sets, run the layered calibration stack and watch drift.

1. **Calibrate and validate**: ECO-SAT-13 Calibration and labelling CLIs, ECO-SAT-08 Calibration engine and ground truth, ECO-SAT-09 Layered calibration stack, ECO-SAT-12 Standalone SATIM engine package, ECO-SAT-14 L3 panel-field OCR scripts

- Entry points: `python scripts/fit_satim_calibration.py`, `python scripts/validate_satim_calibration.py`
- Docs: `docs/SATIM_CALIBRATION_PROGRAM.md`

### WF-07 Flight context from screenshots

Extract and vectorize tracks, fuse same-flight screenshots, validate waves, match endpoints and trace every POI along the path.

1. **Flight context**: ECO-FPIM-01 Screenshot route and track extraction, ECO-FPIM-02 Same-flight fusion, waves and endpoints, ECO-FPIM-03 POI tracing, ECO-ING-04 Flight corpus and reconstruction

- Docs: `docs/MODULE_SPEC_FPIM.md`

### WF-08 Imagery and flight correlation

Combine SATIM findings with FPIM evidence, then bind identity at the attribution boundary.

1. **Screen parse**: ECO-RLSM-01 UI segmentation, zones and frame state
1. **Visual analysis**: ECO-SAT-16 Scene sweep
1. **Correlate**: ECO-CORR-01 GIS intelligence layer, ECO-CORR-02 Scene context and review page, ECO-SAT-15 SATIM route findings reporter, ECO-CORE-04 Aviation micro-infrastructure contracts and skill, ECO-ATT-01 POI attribution gate and skills
1. **Review and export**: ECO-CORR-02 Scene context and review page

- Entry points: `POST /api/satim/scene-sweep (Scene Sweep page)`
- GUI capabilities: `satim-scene-sweep`
- Docs: `docs/MODULE_SPEC_CORRIM.md`

### WF-09 AI imagery dual run (ADR 0006)

Run a provider-neutral vision lane beside deterministic extraction, ingest its results into RLSM as their own lane, and stage dual-run evidence.

1. **Screen parse**: ECO-AI-02 Vision-result ingest into RLSM
1. **Visual analysis**: ECO-AI-01 ADR 0006 dual-run and producer package
1. **Review and export**: ECO-AI-01 ADR 0006 dual-run and producer package, ECO-SAT-05 Provisional signal adapter

- Entry points: `python scripts/build_ai_imagery_producer_package_v2.py`

### WF-10 Terrain reference

Fetch GEBCO bathymetry and derive terrain layers for georeference and terrain landforms.

1. **Acquire**: ECO-TER-01 GEBCO bathymetry and terrain derivatives
1. **Georeference**: ECO-TER-01 GEBCO bathymetry and terrain derivatives

- Entry points: `python scripts/fetch_gebco_pr.py`

### WF-11 Imported flight track files

An operator uploads CSV, KML, KMZ or GPX track files; FPIM parses them, the ingest tier stores the bytes and points by SHA-256 and lists candidate links to flight-corpus records, and the tracks are drawn on the shared evidence map and exported as GeoJSON.

1. **Custody**: ECO-ING-12 Imported track files and corpus candidates
1. **Flight context**: ECO-FPIM-04 Track file parsers (CSV/KML/KMZ/GPX), ECO-ING-12 Imported track files and corpus candidates
1. **Review and export**: ECO-ING-12 Imported track files and corpus candidates

- Entry points: `POST /api/tracks/imported (Flight Archive → Track files)`
- GUI capabilities: `flight-track-file-import`
- Docs: `docs/MODULE_SPEC_FPIM.md`, `docs/GIS_VIEWER_API.md`

## Components

### Core

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-CORE-01 | **Geodesy and screenshot colour constants** — Shared geodesic primitives and the FR24 screenshot colour-detection constants every screen reader uses. | MODULE | Screen parse, Georeference | `src/skywatcher/core/geo_utils.py`<br>`src/skywatcher/core/route_visual_constants.py` | `KEEP` |
| ECO-CORE-02 | **Boundary manifest and ecosystem registry loader** — The import-boundary manifest (enforced by tests/test_module_boundaries.py) and the loader for this registry. | MODULE | Calibrate and validate | `src/skywatcher/core/module_boundaries.py`<br>`src/skywatcher/core/imagery_ecosystem.py` | `KEEP` |
| ECO-CORE-03 | **Static reference registries** — Airspace footprint gazetteer and the FR24 POI/icon reference registry that screen readers and POI tracing match against. | MODULE | Georeference, Flight context | `src/skywatcher/registry/airspace_footprints.py`<br>`src/skywatcher/registry/fr24_poi_icons.py` | `KEEP` |
| ECO-CORE-04 | **Aviation micro-infrastructure contracts and skill** — Truth contracts and geometry adjudication for helipads, aprons, hangars and landing zones, with the agent skill that applies them without promoting proximity into identity. | SKILL | Visual analysis, Correlate | `src/skywatcher/core/aviation_microinfrastructure.py`<br>`src/skywatcher/core/aviation_geometry_adjudication.py`<br>`skills/aviation-microinfrastructure-adjudication/SKILL.md` | `KEEP` |

### Imagery acquisition

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-ACQ-01 | **Imagery MCP server** — FastMCP server that fetches, caches, manifests and compares satellite tiles and routes tile metadata into the satellite-manifest ingest. | SERVICE | Acquire, Custody | `imagery/__init__.py`<br>`imagery/server.py`<br>`imagery/cache.py`<br>`imagery/config.py`<br>`imagery/geo.py`<br>`imagery/manifest.py`<br>`imagery/models.py`<br>`imagery/sink.py`<br>`imagery/compare.py` | `KEEP`<br>imagery/compare.py is a lightweight pixel diff; any change finding must go through SATIM temporal change (VAE-TMP-*) with artifact adjudication before it is reported. |
| ECO-ACQ-02 | **Imagery providers** — Provider adapters for NASA GIBS, Copernicus Data Space and Sentinel Hub behind one interface. | PACKAGE | Acquire | `imagery/providers/*.py` | `KEEP` |

### Terrain reference

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-TER-01 | **GEBCO bathymetry and terrain derivatives** — Fetches GEBCO bathymetry for the Puerto Rico extent and computes slope and other terrain derivatives used as terrain reference. | PACKAGE | Acquire, Georeference | `gebco/*.py`<br>`scripts/fetch_gebco_pr.py` | `KEEP` |

### FR24 ingest

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-ING-01 | **Screenshot source, identity and metadata** — Where screenshots come from, their stable identity, duplicate detection and EXIF/file metadata. | MODULE | Acquire, Custody | `src/skywatcher/fr24/screenshot_source.py`<br>`src/skywatcher/fr24/screenshot_identity.py`<br>`src/skywatcher/fr24/screenshot_metadata.py`<br>`src/skywatcher/fr24/duplicate_detection.py` | `KEEP` |
| ECO-ING-02 | **Operator screenshot intake** — Durable fail-closed screenshot jobs, certification, the scoped RLSM extraction adapter, the upload API and the FR24 Intake page. | SERVICE | Custody, Screen parse, Review and export | `src/skywatcher/fr24/screenshot_jobs.py`<br>`src/skywatcher/fr24/screenshot_certification.py`<br>`src/skywatcher/fr24/screenshot_rlsm_adapter.py`<br>`server/backend/screenshot_router.py`<br>`frontend/src/pages/FR24Intake.jsx` | `KEEP` |
| ECO-ING-03 | **OCR abstraction and telemetry parsing** — Wraps RLSM region OCR and parses/validates the telemetry fields (altitude, speed, coordinates) read from panels. | MODULE | Screen parse | `src/skywatcher/fr24/flightradar24_ocr.py`<br>`src/skywatcher/fr24/ocr_normalization.py`<br>`src/skywatcher/fr24/telemetry_parser.py`<br>`src/skywatcher/fr24/telemetry_validation.py` | `KEEP` |
| ECO-ING-04 | **Flight corpus and reconstruction** — Transactional flight-corpus persistence, coverage and acquisition ledgers and flight reconstruction from screenshot observations. | MODULE | Flight context, Custody | `src/skywatcher/fr24/flight_corpus.py`<br>`src/skywatcher/fr24/flight_coverage.py`<br>`src/skywatcher/fr24/flight_reconstruction.py`<br>`src/skywatcher/fr24/acquisition_receipts.py` | `KEEP`<br>Flight reconstruction is FPIM semantics hosted in the ingest tier; it may only consume FPIM track outputs, never re-derive behaviour. |
| ECO-ING-05 | **Ingest database, review status and CLI support** — SQLite schema and migrations, review-status handling, CLI helpers and the gated, no-intent mission classification. | MODULE | Custody, Review and export | `src/skywatcher/fr24/__init__.py`<br>`src/skywatcher/fr24/database.py`<br>`src/skywatcher/fr24/database_migrations.py`<br>`src/skywatcher/fr24/review_status.py`<br>`src/skywatcher/fr24/cli_support.py`<br>`src/skywatcher/fr24/mission_classification.py` | `KEEP`<br>mission_classification.py must stay inside the revised no-intent policy; it is not an imagery output. |
| ECO-ING-06 | **Observation projection and federation export** — Review-only MFL projection, Spiderweb export/intake adapters, event and selected-candidate exports and the Observations page. | MODULE | Review and export | `src/skywatcher/fr24/screenshot_mfl_projection.py`<br>`src/skywatcher/fr24/spiderweb_export.py`<br>`fr24/spiderweb_adapter.py`<br>`fr24/event_export.py`<br>`fr24/selected_export.py`<br>`frontend/src/pages/Observations.jsx` | `CLASSIFIED_IN_PLACE` (phase 0)<br>fr24/ exporters were unclassified until this registry; they now sit in the fr24_ingest boundary bucket. |
| ECO-ING-07 | **Corpus batch operations** — Full-corpus batch planning and running, daily batch, log verification, manifest audit, screenshot inventory and sidecar reconciliation. | MODULE | Custody | `fr24/batch_plan.py`<br>`fr24/batch_run.py`<br>`fr24/batch_status.py`<br>`fr24/todays_batch.py`<br>`fr24/log_verify.py`<br>`fr24/manifest_audit.py`<br>`fr24/screenshot_inventory.py`<br>`fr24/sidecar_reconcile.py` | `MOVE` (phase 3) → planned location src/skywatcher/fr24/ops/<br>Classified in place into fr24_ingest by this change (phase 0); the move adds re-export shims at the old paths. |
| ECO-ING-08 | **Review queues, dashboards and temporal waves** — Dashboard data and queues, manual review queue, review-queue builder, review state, field selection, fused dedup and the temporal-wave pipeline and dashboard. | MODULE | Review and export, Flight context | `fr24/dashboard_data.py`<br>`fr24/dashboard_queue.py`<br>`fr24/manual_review_queue.py`<br>`fr24/review_queue_builder.py`<br>`fr24/review_state.py`<br>`fr24/field_select.py`<br>`fr24/fused_dedup.py`<br>`fr24/temporal_wave_pipeline.py`<br>`fr24/temporal_wave_dashboard_data.py`<br>`frontend/src/pages/ManualReview.jsx` | `MOVE` (phase 3) → planned location src/skywatcher/fr24/review/<br>Classified in place into fr24_ingest by this change (phase 0). |
| ECO-ING-09 | **Screenshot harvest and intake CLIs** — Quota-aware harvest, checkpoints, packet intake, control-plane and source-drop loaders, media-identity reconciliation, review batches and the icon reference library import. | SCRIPT | Acquire, Custody, Review and export | `scripts/fr24_harvest.py`<br>`scripts/fr24_checkpoint.py`<br>`scripts/fr24_vision_ingest.py`<br>`scripts/ingest_fr24_screenshot_packet.py`<br>`scripts/load_fr24_control_plane.py`<br>`scripts/load_fr24_source_drop.py`<br>`scripts/reconcile_fr24_media_identity.py`<br>`scripts/build_fr24_bbox_icon_review_batch.py`<br>`scripts/build_fr24_capture_review_worklist.py`<br>`scripts/import_fr24_icon_reference_library.py`<br>`scripts/rlsm_normalize_takeout.py` | `KEEP`<br>rlsm_normalize_takeout.py normalizes a photo export into the corpus convention: custody work despite its rlsm_ prefix. |
| ECO-ING-10 | **FR24 image-analysis skill** — Hybrid orchestration package and agent skill that run screen parsing, SATIM visual analysis and review export on FR24 images in triage, standard or forensic mode. | SKILL | Screen parse, Visual analysis, Review and export | `fr24_image_skill/*.py`<br>`skills/skywatcher-fr24-image-analysis/SKILL.md` | `KEEP` |
| ECO-ING-11 | **Screenshot-to-MFL skill** — Agent skill that stages screenshot/PDF/ZIP evidence with provenance and derives reviewable aircraft-field observations without fabricating flight history. | SKILL | Custody, Screen parse, Review and export | `skills/screenshot-to-mfl/SKILL.md` | `KEEP` |
| ECO-ING-12 | **Imported track files and corpus candidates** — SHA-256-idempotent storage of uploaded track files with their original bytes and points, candidate links to flight-corpus records (never bindings), the track import API, the imported_tracks GIS layer and the Flight Archive Track files tab. | SERVICE | Custody, Flight context, Review and export | `src/skywatcher/fr24/track_imports.py`<br>`server/backend/track_import_router.py`<br>`frontend/src/components/skywatcher/ImportedTracksPanel.jsx` | `KEEP`<br>Consumes FPIM track_files output only; it stores and links, and never re-derives geometry or identity. |

### RLSM (Restricted/Lossless Screenshot Mining)

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-RLSM-01 | **UI segmentation, zones and frame state** — Segments app chrome, panels and map area; defines portrait/landscape zones; preprocesses zone crops; persists frame, map-state and GUI-artifact observations. | MODULE | Screen parse | `fr24/ui_segmenter.py`<br>`fr24/rlsm_zones.py`<br>`fr24/rlsm_preprocess.py`<br>`fr24/rlsm_frame_artifacts.py`<br>`fr24/rlsm_playhead.py` | `CLASSIFIED_IN_PLACE` (phase 0) |
| ECO-RLSM-02 | **Corpus OCR runners** — Serial, parallel, strict and certified OCR runners over the screenshot corpus, word-level boxes and partial-frame extraction. | MODULE | Screen parse | `fr24/rlsm_ocr.py`<br>`fr24/rlsm_ocr_parallel.py`<br>`fr24/rlsm_ocr_strict.py`<br>`fr24/rlsm_ocr_certified.py`<br>`fr24/rlsm_wordboxes.py`<br>`fr24/rlsm_partial_extract.py` | `MERGE_VARIANTS` (phase 2) → planned location src/skywatcher/rlsm/ocr/<br>Four runners share one job: merge into one fail-closed engine with serial/parallel modes; certified behaviour becomes the default. |
| ECO-RLSM-03 | **FR24 panel OCR probe, parse and fusion** — Region OCR of FR24 panels, field parsing, multi-pass OCR fusion and the OCR analysis vector. | MODULE | Screen parse | `fr24/ocr_probe.py`<br>`fr24/ocr_parse.py`<br>`fr24/ocr_fusion.py`<br>`fr24/ocr_analysis_vector.py`<br>`fr24/region_ocr.py`<br>`fr24/region_parse.py` | `MOVE` (phase 3) → planned location src/skywatcher/rlsm/panels/<br>Classified in place into the rlsm bucket by this change (phase 0). |
| ECO-RLSM-04 | **Structured extractors and provenance** — Parses stored OCR observations into aircraft, labels and fields, with field-level provenance backfill. | MODULE | Screen parse | `fr24/rlsm_extractors.py`<br>`fr24/rlsm_extractors_certified.py`<br>`fr24/rlsm_provenance.py` | `MERGE_VARIANTS` (phase 2) → planned location src/skywatcher/rlsm/extract/<br>Legacy and certified extractors converge on the certified contract. |
| ECO-RLSM-05 | **Map and GUI icons** — Adjacent and standalone icon detection, with conservative certified variants and truncation receipts. | MODULE | Screen parse | `fr24/rlsm_icons.py`<br>`fr24/rlsm_icons_certified.py`<br>`fr24/rlsm_standalone_icons.py`<br>`fr24/rlsm_standalone_icons_certified.py` | `MERGE_VARIANTS` (phase 2) → planned location src/skywatcher/rlsm/icons/ |
| ECO-RLSM-06 | **Aircraft markers** — Fail-closed localization of the selected aircraft glyph, its pixel centroid and rotation. | MODULE | Screen parse | `fr24/rlsm_aircraft_markers.py` | `MOVE` (phase 3) → planned location src/skywatcher/rlsm/markers/<br>Classified in place into the rlsm bucket by this change (phase 0). |
| ECO-RLSM-07 | **Place labels, gazetteer and anchors** — GNIS-backed gazetteer for map labels, endpoint place-name harvest, geo-anchors and per-screenshot calibration anchors. | MODULE | Georeference | `fr24/rlsm_gazetteer.py`<br>`fr24/zone_label_harvest.py`<br>`fr24/rlsm_geo_anchors.py`<br>`fr24/rlsm_anchors.py` | `MOVE` (phase 3) → planned location src/skywatcher/rlsm/georef/<br>Classified in place into the rlsm bucket by this change (phase 0). |
| ECO-RLSM-08 | **Georeference and spatial truth** — Evidence-gated screenshot and aircraft georeferencing, the spatial-truth schema migration and the Spatial Truth page. | MODULE | Georeference | `fr24/rlsm_georeference.py`<br>`fr24/rlsm_spatial_schema.py`<br>`frontend/src/pages/SpatialTruth.jsx` | `MOVE` (phase 3) → planned location src/skywatcher/rlsm/georef/<br>Classified in place into the rlsm bucket by this change (phase 0). Imports integration/geo_calibration.py, which is unclassified. |
| ECO-RLSM-09 | **Screenshot-intelligence pipeline and certification** — Single-command corpus pipeline, the end-to-end screenshot-intelligence pipeline (v1 and certified v2), its audits and deterministic export. | MODULE | Screen parse, Calibrate and validate, Review and export | `fr24/rlsm_pipeline.py`<br>`fr24/rlsm_intelligence_pipeline.py`<br>`fr24/rlsm_intelligence_pipeline_v2.py`<br>`fr24/rlsm_intelligence_audit.py`<br>`fr24/rlsm_intelligence_audit_v2.py`<br>`fr24/rlsm_intelligence_export.py`<br>`run-rlsm.sh` | `MERGE_VARIANTS` (phase 2) → planned location src/skywatcher/rlsm/pipeline/<br>v1 and v2 pipelines/audits run side by side; v2's certified stage policy becomes the only path. |
| ECO-RLSM-10 | **Corpus source, coverage and search** — Source-file availability and reconciliation, coverage report, CSV/JSONL export and provenance-aware corpus search. | MODULE | Custody, Review and export | `fr24/rlsm_source_availability.py`<br>`fr24/rlsm_source_reconcile.py`<br>`fr24/rlsm_coverage.py`<br>`fr24/rlsm_export.py`<br>`fr24/rlsm_cave_search.py` | `MOVE` (phase 3) → planned location src/skywatcher/rlsm/corpus/<br>Classified in place into the rlsm bucket by this change (phase 0). |
| ECO-RLSM-11 | **OCR recovery passes** — Diacritic re-extraction, tail-number recovery (raw text, text mining, Levenshtein, re-OCR), heading recovery, side-field mining, OCR benchmarking and registry validation. | SCRIPT | Screen parse, Calibrate and validate | `scripts/rlsm_diacritic_repoi.py`<br>`scripts/rlsm_ocr_retry_tails.py`<br>`scripts/rlsm_recover_tails_by_rawtext.py`<br>`scripts/rlsm_recover_tails_textmine.py`<br>`scripts/rlsm_recover_tails_levenshtein.py`<br>`scripts/rlsm_heading_vision.py`<br>`scripts/rlsm_side_mining.py`<br>`scripts/rlsm_ocr_bench.py`<br>`scripts/skywatcher_ocr_registry_validation_pass.py` | `MERGE_VARIANTS` (phase 2)<br>Three tail-recovery passes become one recovery stage with ordered strategies and per-field provenance. |
| ECO-RLSM-12 | **Unlabeled POI and icon passes** — Re-detection of unlabeled map features with UI masking, their geocoding and clustering, icon clustering and icon crop materialisation. | SCRIPT | Screen parse, Georeference | `scripts/rlsm_redetect_unlabeled.py`<br>`scripts/rlsm_geocode_unlabeled.py`<br>`scripts/rlsm_cluster_unlabeled_pois.py`<br>`scripts/rlsm_icon_cluster.py`<br>`scripts/rlsm_capture_icon_crops.py` | `KEEP` |
| ECO-RLSM-13 | **Corpus operations CLIs** — Corpus inventory, quality audit, source-availability reconciliation, cluster-first review worklist and calibration sync to the visual pipeline. | SCRIPT | Custody, Calibrate and validate, Review and export | `scripts/rlsm_inventory.py`<br>`scripts/rlsm_quality_audit.py`<br>`scripts/rlsm_reconcile_source_availability.py`<br>`scripts/rlsm_review_worklist.py`<br>`scripts/sync_rlsm_calibration.py` | `KEEP` |
| ECO-RLSM-14 | **Behaviour analytics scripts under the RLSM prefix** — Phase A/B/C/E/H corpus analytics: sighting maps by operator, aircraft co-occurrence networks, route inference, month-over-month operational change and an empirical sighting forecast with a watchlist. | SCRIPT | Flight context, Correlate | `scripts/rlsm_spatial_map.py`<br>`scripts/rlsm_network_graph.py`<br>`scripts/rlsm_route_inference.py`<br>`scripts/rlsm_change_detection.py`<br>`scripts/rlsm_predictive.py` | `RECLASSIFY` (phase 1) → FPIM<br>These read no pixels; they analyse aircraft and operator behaviour, which is FPIM's (and, for co-occurrence, CORRIM's) remit. Rename away from rlsm_ and review the forecast/watchlist against the frozen no-intent ontology before any further use. |

### SATIM

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-SAT-01 | **VAE capability catalog** — Requirements catalog of every visual element the engine should identify, with honest status. | MODULE | Calibrate and validate | `src/skywatcher/satim/capabilities.py`<br>`src/skywatcher/satim/__init__.py` | `KEEP` |
| ECO-SAT-02 | **Artifact assessment protocol** — Artifact taxonomy, engine, compound artifacts, confidence ledger, gold fixtures, restriction gate and the classifier CLI. | PACKAGE | Visual analysis, Calibrate and validate | `src/skywatcher/satim/artifacts/*.py`<br>`scripts/classify_satim_artifacts.py` | `KEEP` |
| ECO-SAT-03 | **Landscape morphology** — Pixel feature extractor, agricultural-mosaic classifier with twelve negative controls, calibration, benchmark and field segmentation. | PACKAGE | Visual analysis, Calibrate and validate | `src/skywatcher/satim/landscape/*.py` | `KEEP` |
| ECO-SAT-04 | **Dirt-path tracer** — Traces unpaved tracks among vegetation, served by the dirt-path API and the Dirt-Path Tracer page. | PACKAGE | Visual analysis, Review and export | `src/skywatcher/satim/paths/*.py`<br>`server/backend/satim_paths_router.py`<br>`frontend/src/pages/DirtPathTracer.jsx` | `KEEP` |
| ECO-SAT-05 | **Provisional signal adapter** — Offline adapter from legacy SATIM outputs to ADR 0006 provisional signals. | MODULE | Review and export | `src/skywatcher/satim/provisional_signal.py` | `KEEP` |
| ECO-SAT-06 | **Feature scoring engines** — Root scoring modules for cut/fill, linear corridors, patchwork, road ends, water features and temporal change; they score signals supplied upstream. | MODULE | Visual analysis | `satim_cut_fill.py`<br>`satim_linear_corridor.py`<br>`satim_patchwork.py`<br>`satim_road_end.py`<br>`satim_water_feature.py`<br>`satim_temporal_change.py` | `MOVE` (phase 3) → planned location src/skywatcher/satim/scoring/<br>Move with re-export shims at the root, recorded in SHIM_MODULE_BUCKETS, as the earlier module reorg did. |
| ECO-SAT-07 | **Artifact, seam and geometry filters** — Artifact filter, tile-seam classifier and causal-origin firewall, parallax/mosaic-seam geometry, render-diff auto-labelling and the contradiction resolver. | MODULE | Visual analysis | `satim_artifact_filter.py`<br>`satim_tile_seam_classifier.py`<br>`satim_geometry.py`<br>`satim_render_diff.py`<br>`satim_contradiction_resolver.py` | `MOVE` (phase 3) → planned location src/skywatcher/satim/artifacts/filters/ |
| ECO-SAT-08 | **Calibration engine and ground truth** — Calibration engine, ensemble calibrator, empirical re-fit, shared labelled-outcome store and the Calibration page. | MODULE | Calibrate and validate | `satim_calibration.py`<br>`satim_ensemble_calibrator.py`<br>`satim_fit.py`<br>`satim_ground_truth.py`<br>`frontend/src/pages/Calibration.jsx` | `MOVE` (phase 3) → planned location src/skywatcher/satim/calibration/ |
| ECO-SAT-09 | **Layered calibration stack** — L1 segmenter, L2 route, L3 OCR, L4 registry and L5 synthetic-boundary/seam-shadow calibration, feature families, candidate extraction, GIS overlay and multi-date validation. | PACKAGE | Calibrate and validate, Visual analysis | `fr24/calibration/*.py`<br>`fr24/calibration/features/*.py` | `MOVE` (phase 3) → planned location src/skywatcher/satim/calibration/layers/<br>l3_ocr_scoring.py and l1_segmenter_calibration.py calibrate RLSM extraction, and l2_route_calibration.py calibrates FPIM route extraction: on the move they go to their owners' calibration packages. |
| ECO-SAT-10 | **Engine protocol runner** — Manifest-driven SATIM engine protocol runner. | MODULE | Visual analysis, Calibrate and validate | `fr24/satim_engine.py` | `MOVE` (phase 3) → planned location src/skywatcher/satim/engine/ |
| ECO-SAT-11 | **Dead SATIM engine shims** — satim_engine_core.py is a deprecated shim of satim_engine.py; satim_engine_patch_probe.py is a two-line helper nothing imports. | MODULE | Visual analysis | `fr24/satim_engine_core.py`<br>`fr24/satim_engine_patch_probe.py` | `RETIRE` (phase 1)<br>Delete the probe; delete the shim once no caller imports fr24.satim_engine_core. |
| ECO-SAT-12 | **Standalone SATIM engine package** — Installable SATIM engine with its own CLI, config, release and tests; imports nothing from this repository. | TOOL | Visual analysis, Calibrate and validate | `tools/satim_engine/pyproject.toml` | `KEEP` |
| ECO-SAT-13 | **Calibration and labelling CLIs** — Fit, validate, drift-report, cross-source check, review-label harvest, label scoring, render-diff auto-labelling and the runtime media decoder. | SCRIPT | Calibrate and validate, Custody | `scripts/fit_satim_calibration.py`<br>`scripts/validate_satim_calibration.py`<br>`scripts/satim_calibration_drift_report.py`<br>`scripts/satim_cross_source_check.py`<br>`scripts/satim_harvest_review_labels.py`<br>`scripts/satim_score_labels.py`<br>`scripts/satim_render_diff_autolabel.py`<br>`scripts/satim_media_decoder.py` | `KEEP` |
| ECO-SAT-14 | **L3 panel-field OCR scripts** — Extract FR24 panel fields from OCR text and build L3 predictions with registry enrichment. | SCRIPT | Screen parse, Calibrate and validate | `scripts/extract_satim_l3_panel_fields.py`<br>`scripts/build_satim_l3_predictions.py` | `RECLASSIFY` (phase 2) → RLSM<br>Reading panel fields is screen parsing, not imagery analysis; rename without the satim_ prefix and hand them to RLSM. |
| ECO-SAT-15 | **SATIM route findings reporter** — Standalone read-only report generator over SATIM route findings; imports nothing from this repository. | TOOL | Correlate, Review and export | `tools/satim_route_findings/pyproject.toml` | `KEEP`<br>Route findings combine imagery with flight context; if it ever imports repository code it must sit in CORRIM. |
| ECO-SAT-16 | **Scene sweep** — Unprompted inventory of notable ground features: builds a fixed vision-model request, then checks, merges and relates the answer in code. Calls no provider itself. | PACKAGE | Visual analysis | `src/skywatcher/satim/scene_sweep/*.py` | `KEEP` |

### FPIM

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-FPIM-01 | **Screenshot route and track extraction** — Route-colour extraction, track vectorization and its strict adapter, and certified pixel-first flight-track extraction. | MODULE | Flight context | `fr24/route_extractor.py`<br>`fr24/track_vectorizer.py`<br>`fr24/track_vectorizer_strict.py`<br>`fr24/rlsm_flight_track.py`<br>`fr24/rlsm_flight_track_certified.py` | `MERGE_VARIANTS` (phase 2) → planned location src/skywatcher/fpim/tracks/<br>rlsm_flight_track*.py and track_vectorizer_strict.py were classified in place into fpim by this change; the merge drops the misleading rlsm_ prefix. |
| ECO-FPIM-02 | **Same-flight fusion, waves and endpoints** — Multi-screenshot same-flight fusion, temporal-wave physics validation and airport endpoint matching. | MODULE | Flight context | `fr24/flight_fusion.py`<br>`fr24/wave_validator.py`<br>`fr24/endpoint_matcher.py` | `MOVE` (phase 3) → planned location src/skywatcher/fpim/tracks/ |
| ECO-FPIM-03 | **POI tracing** — Exhaustive enumeration of every POI along or near a flight path against the static footprint gazetteer. | MODULE | Flight context | `src/skywatcher/correlation/footprint_proximity.py` | `KEEP` |
| ECO-FPIM-04 | **Track file parsers (CSV/KML/KMZ/GPX)** — Stdlib-only, hardened parsing of exported flight-track files (CSV layouts, KML gx:Track/points/LineString, KMZ, GPX) into WGS84 segments with raw identity, time basis, CRS basis and diagnostics; refuses segments under two points and never synthesizes identity. | MODULE | Flight context | `src/skywatcher/fpim/track_files.py` | `KEEP` |

### CORRIM

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-CORR-01 | **GIS intelligence layer** — Puerto Rico infrastructure graph, corridor analysis, heatmaps and anomaly detection: the CORRIM tier that may combine SATIM imagery findings with FPIM flight and POI evidence. Root gis_intelligence.py is its re-export shim. | MODULE | Correlate | `src/skywatcher/corrim/gis_intelligence.py`<br>`gis_intelligence.py` | `KEEP` |
| ECO-CORR-02 | **Scene context and review page** — Pairs a checked scene sweep with flight track, logged captures and utility records, ranks sites for review, and serves the Scene Sweep page. Includes the diagnostic, non-production model runner. | PACKAGE | Correlate, Review and export | `src/skywatcher/corrim/scene_context.py`<br>`src/skywatcher/corrim/map_position.py`<br>`server/backend/satim_scene_sweep_router.py`<br>`server/backend/scene_sweep_executor.py`<br>`frontend/src/pages/SceneSweep.jsx` | `KEEP` |

### AI imagery (ADR 0006)

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-AI-01 | **ADR 0006 dual-run and producer package** — Provider-neutral, offline dual-run projection, admission and handoff, legacy-shadow export and producer-package v2 builder. | PACKAGE | Visual analysis, Calibrate and validate, Review and export | `src/skywatcher/ai_imagery/__init__.py`<br>`src/skywatcher/ai_imagery/_dual_run_common.py`<br>`src/skywatcher/ai_imagery/dual_run_admission.py`<br>`src/skywatcher/ai_imagery/dual_run_handoff.py`<br>`src/skywatcher/ai_imagery/dual_run_projection.py`<br>`src/skywatcher/ai_imagery/legacy_shadow_export.py`<br>`src/skywatcher/ai_imagery/producer_package.py`<br>`scripts/build_ai_imagery_producer_package_v2.py` | `CLASSIFY` (phase 1)<br>Not yet in the boundary manifest; add an ai_imagery bucket allowed {core, rlsm, satim}. |
| ECO-AI-02 | **Vision-result ingest into RLSM** — Ingests provider-neutral aviation vision extraction results and the vision CSV lane into the RLSM store. | MODULE | Screen parse, Custody | `src/skywatcher/ai_imagery/vision_result_ingest.py`<br>`scripts/ingest_vision_result_to_rlsm.py`<br>`scripts/ingest_vision_csv_to_rlsm.py` | `CLASSIFY` (phase 1)<br>Model output is a separate evidence lane: it lands in RLSM tables marked as vision-derived and never overwrites pixel or OCR evidence. |

### Attribution

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-ATT-01 | **POI attribution gate and skills** — Fail-closed geometry-binding gate and the five POI attribution skills: parcel resolver, facility-class profiler, operator attribution, promotion gate and end-to-end operator. | SKILL | Correlate | `poi_attribution/*.py`<br>`skills/poi-parcel-resolver/SKILL.md`<br>`skills/poi-facility-class-profiler/SKILL.md`<br>`skills/poi-operator-attribution/SKILL.md`<br>`skills/poi-attribution-promotion-gate/SKILL.md`<br>`skills/poi-attribution-operator/SKILL.md` | `KEEP`<br>This is the external identity-binding boundary (VAE-REL-005): SATIM candidates reach it only through CORRIM, and nothing here feeds back into SATIM. |

### Legacy

| ID | Component | Kind | Stages | Paths | Plan |
|---|---|---|---|---|---|
| ECO-LEG-01 | **Mixed-domain legacy surfaces** — rlsm_unlabeled.py mixes screen reading with semantic POI claims; satim_visual_route_gap.py mixes imagery with route behaviour. Both are quarantined. | MODULE | Screen parse, Correlate | `fr24/rlsm_unlabeled.py`<br>`satim_visual_route_gap.py` | `RETIRE` (phase 4)<br>Replacements: ECO-RLSM-12 for unlabeled features, ECO-CORR-01 for imagery-route gaps. |

## Reorganization plan

### Phase 0: Classify in place (this change)

Add the rlsm boundary bucket; classify the 65 previously unclassified fr24/ modules into rlsm, fpim, fr24_ingest and satim; enforce that every file has one bucket and that RLSM imports no analytical bucket.

- ECO-ING-06 Observation projection and federation export — `CLASSIFIED_IN_PLACE`
- ECO-RLSM-01 UI segmentation, zones and frame state — `CLASSIFIED_IN_PLACE`

### Phase 1: Correct groupings and retire dead code

Rename the behaviour-analytics rlsm_ scripts into FPIM and review the forecast against the no-intent ontology; add an ai_imagery bucket; delete satim_engine_patch_probe.py.

- ECO-SAT-11 Dead SATIM engine shims — `RETIRE`
- ECO-RLSM-14 Behaviour analytics scripts under the RLSM prefix — `RECLASSIFY`
- ECO-AI-01 ADR 0006 dual-run and producer package — `CLASSIFY`
- ECO-AI-02 Vision-result ingest into RLSM — `CLASSIFY`

### Phase 2: Merge parallel variants

Collapse serial/parallel/strict/certified OCR runners, legacy/certified extractors and icons, v1/v2 intelligence pipelines and audits, the three tail-recovery passes and the flight-track variants into one certified implementation each.

- ECO-RLSM-02 Corpus OCR runners — `MERGE_VARIANTS`
- ECO-RLSM-04 Structured extractors and provenance — `MERGE_VARIANTS`
- ECO-RLSM-05 Map and GUI icons — `MERGE_VARIANTS`
- ECO-RLSM-09 Screenshot-intelligence pipeline and certification — `MERGE_VARIANTS`
- ECO-RLSM-11 OCR recovery passes — `MERGE_VARIANTS`
- ECO-SAT-14 L3 panel-field OCR scripts — `RECLASSIFY`
- ECO-FPIM-01 Screenshot route and track extraction — `MERGE_VARIANTS`

### Phase 3: Move into canonical packages

Create src/skywatcher/rlsm/ and move RLSM, SATIM root scoring and calibration, FPIM track extraction and FR24 ops into their packages, leaving re-export shims recorded in SHIM_MODULE_BUCKETS.

- ECO-ING-07 Corpus batch operations — `MOVE`
- ECO-ING-08 Review queues, dashboards and temporal waves — `MOVE`
- ECO-RLSM-03 FR24 panel OCR probe, parse and fusion — `MOVE`
- ECO-RLSM-06 Aircraft markers — `MOVE`
- ECO-RLSM-07 Place labels, gazetteer and anchors — `MOVE`
- ECO-RLSM-08 Georeference and spatial truth — `MOVE`
- ECO-RLSM-10 Corpus source, coverage and search — `MOVE`
- ECO-SAT-06 Feature scoring engines — `MOVE`
- ECO-SAT-07 Artifact, seam and geometry filters — `MOVE`
- ECO-SAT-08 Calibration engine and ground truth — `MOVE`
- ECO-SAT-09 Layered calibration stack — `MOVE`
- ECO-SAT-10 Engine protocol runner — `MOVE`
- ECO-FPIM-02 Same-flight fusion, waves and endpoints — `MOVE`

### Phase 4: Retire shims and legacy

Delete the re-export shims once nothing imports them, and retire the quarantined legacy surfaces after their replacements are certified.

- ECO-LEG-01 Mixed-domain legacy surfaces — `RETIRE`

Every move keeps a re-export shim at the old path, recorded in `SHIM_MODULE_BUCKETS`,
until phase 4; GUI-parity mappings and docs move in the same change as the code.
