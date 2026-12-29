"""Single source of truth for the Core / SATIM / FPIM / CORRIM module boundary.

Each bucket is a set of glob patterns (relative to the repo root) describing
which files belong to it. This is a *classification* manifest, not a physical
layout requirement — some files were moved to a new canonical package during
the module reorg (see docs/ADR_SKYWATCHER_MODULE_BOUNDARIES.md), others are
classified in place because they were already cohesive.

ALLOWED_IMPORTS encodes the layering rule enforced by
tests/test_module_boundaries.py:

    core   : importable by anyone; imports only stdlib/third-party.
    rlsm   : screen-state mining (UI, OCR, icons, markers, georeference).
             Imports core only; every analytical bucket may import it.
    satim  : imports core + rlsm + stdlib/third-party. MUST NOT import fpim or corrim.
    fpim   : imports core + rlsm + stdlib/third-party. MUST NOT import satim or corrim.
    corrim : imports core + rlsm + satim + fpim + ocean + stdlib/third-party. The
             ONLY bucket permitted to combine satim, fpim and watcher components.
    ocean  : vessel (WATER.MARITIME) providers and records. Imports core +
             stdlib/third-party only. Each watcher component is such a bucket;
             CORRIM is where components are combined (docs/adr/ADR-0008).
    legacy : quarantine. Not importable by core/satim/fpim/corrim — only by its
             own backward-compat shims/orchestrators.

MODULE_IMPORT_EXCEPTIONS records narrow, explicit, intentional exceptions to
the bucket-level rule above, keyed by file path (relative to repo root). The
one exception today: skywatcher.core.readiness_engine reads SATIM's
calibration status report (fr24/calibration/readiness_adapter.py) to fold it
into Core's own readiness aggregation contract. This is a "consume a status
artifact for aggregation" relationship, not a "combine evidentiary outputs"
relationship — CORRIM's exclusive role remains combining SATIM's and FPIM's
*analytical* outputs (imagery findings + flight-path/POI evidence) for
correlation scoring. See the ADR's Rationale section for the full reasoning.
"""

from __future__ import annotations

MODULE_BOUNDARIES: dict[str, list[str]] = {
    "core": [
        "src/skywatcher/core/**/*.py",
        "src/skywatcher/registry/**/*.py",
    ],
    "satim": [
        "src/skywatcher/satim/**/*.py",
        "satim_artifact_filter.py",
        "satim_calibration.py",
        "satim_contradiction_resolver.py",
        "satim_cut_fill.py",
        "satim_ensemble_calibrator.py",
        "satim_fit.py",
        "satim_geometry.py",
        "satim_ground_truth.py",
        "satim_linear_corridor.py",
        "satim_patchwork.py",
        "satim_render_diff.py",
        "satim_road_end.py",
        "satim_temporal_change.py",
        "satim_tile_seam_classifier.py",
        "satim_water_feature.py",
        "fr24/calibration/**/*.py",
        "fr24/satim_engine.py",
        "fr24/satim_engine_core.py",
        "fr24/satim_engine_patch_probe.py",
    ],
    "fpim": [
        "src/skywatcher/fpim/**/*.py",
        # Reclassified from an earlier "correlation" (CORRIM) assignment: this
        # module matches a flight-path point against a static POI/footprint
        # gazetteer (skywatcher.registry.airspace_footprints, Core) with no
        # SATIM imagery involved — that's FPIM's POI-tracing responsibility,
        # not a SATIM+FPIM combination. See docs/MODULE_SPEC_FPIM.md.
        "src/skywatcher/correlation/**/*.py",
        "fr24/route_extractor.py",
        "fr24/track_vectorizer.py",
        "fr24/flight_fusion.py",
        "fr24/wave_validator.py",
        "fr24/endpoint_matcher.py",
        # Classified in place (imagery ecosystem phase 1): pixel-first flight-track
        # extraction and the fail-closed vectorizer adapter are FPIM's "extract and
        # vectorize flight tracks" responsibility even though they carry rlsm_ names.
        "fr24/rlsm_flight_track.py",
        "fr24/rlsm_flight_track_certified.py",
        "fr24/track_vectorizer_strict.py",
    ],
    "corrim": [
        "src/skywatcher/corrim/**/*.py",
        "src/skywatcher/fusion/**/*.py",
    ],
    # OceanWatcher: the first watcher component package. See ADR-0008.
    "ocean": [
        "src/skywatcher/ocean/**/*.py",
    ],
    # FR24 screenshot-ingest ownership package (repository-boundary correction:
    # FR24 screenshot processing is owned by skywatcher-pr). It consolidates the
    # OCR/telemetry/reconstruction/database responsibilities and therefore is the
    # top consumer of SATIM- and FPIM-classified fr24 helpers; it wraps existing
    # (unclassified) fr24/* implementation modules. See
    # docs/ADR_SKYWATCHER_MODULE_BOUNDARIES.md.
    "fr24_ingest": [
        "src/skywatcher/fr24/**/*.py",
        # Classified in place (imagery ecosystem phase 1): FR24 corpus operations
        # — batch planning/running, review queues, dashboards, dedup, exports and
        # reconciliation. They orchestrate RLSM/FPIM outputs; they analyse no pixels.
        "fr24/batch_plan.py",
        "fr24/batch_run.py",
        "fr24/batch_status.py",
        "fr24/dashboard_data.py",
        "fr24/dashboard_queue.py",
        "fr24/event_export.py",
        "fr24/field_select.py",
        "fr24/fused_dedup.py",
        "fr24/log_verify.py",
        "fr24/manifest_audit.py",
        "fr24/manual_review_queue.py",
        "fr24/review_queue_builder.py",
        "fr24/review_state.py",
        "fr24/screenshot_inventory.py",
        "fr24/selected_export.py",
        "fr24/sidecar_reconcile.py",
        "fr24/spiderweb_adapter.py",
        "fr24/temporal_wave_dashboard_data.py",
        "fr24/temporal_wave_pipeline.py",
        "fr24/todays_batch.py",
    ],
    # RLSM (Restricted/Lossless Screenshot Mining): reads screen state from
    # map-app screenshots — UI segmentation, zones, OCR, word boxes, labels,
    # icons, aircraft markers, georeference and the screenshot-intelligence
    # pipeline. It is the layer SATIM, FPIM and ingest consume; it imports only
    # Core. Classified in place; see docs/MODULE_SPEC_RLSM.md.
    "rlsm": [
        "fr24/rlsm_aircraft_markers.py",
        "fr24/rlsm_anchors.py",
        "fr24/rlsm_cave_search.py",
        "fr24/rlsm_coverage.py",
        "fr24/rlsm_export.py",
        "fr24/rlsm_extractors.py",
        "fr24/rlsm_extractors_certified.py",
        "fr24/rlsm_frame_artifacts.py",
        "fr24/rlsm_gazetteer.py",
        "fr24/rlsm_geo_anchors.py",
        "fr24/rlsm_georeference.py",
        "fr24/rlsm_icons.py",
        "fr24/rlsm_icons_certified.py",
        "fr24/rlsm_intelligence_audit.py",
        "fr24/rlsm_intelligence_audit_v2.py",
        "fr24/rlsm_intelligence_export.py",
        "fr24/rlsm_intelligence_pipeline.py",
        "fr24/rlsm_intelligence_pipeline_v2.py",
        "fr24/rlsm_ocr.py",
        "fr24/rlsm_ocr_certified.py",
        "fr24/rlsm_ocr_parallel.py",
        "fr24/rlsm_ocr_strict.py",
        "fr24/rlsm_partial_extract.py",
        "fr24/rlsm_playhead.py",
        "fr24/rlsm_pipeline.py",
        "fr24/rlsm_preprocess.py",
        "fr24/rlsm_provenance.py",
        "fr24/rlsm_source_availability.py",
        "fr24/rlsm_source_reconcile.py",
        "fr24/rlsm_spatial_schema.py",
        "fr24/rlsm_standalone_icons.py",
        "fr24/rlsm_standalone_icons_certified.py",
        "fr24/rlsm_wordboxes.py",
        "fr24/rlsm_zones.py",
        "fr24/ui_segmenter.py",
        "fr24/ocr_*.py",
        "fr24/region_ocr.py",
        "fr24/region_parse.py",
        "fr24/zone_label_harvest.py",
    ],
    "legacy": [
        "src/skywatcher/legacy/**/*.py",
        # Mixed-domain compatibility surfaces. They remain callable by explicit
        # legacy/orchestrator paths but are prohibited inputs to new canonical
        # visual-reasoning logic.
        "fr24/rlsm_unlabeled.py",
        "satim_visual_route_gap.py",
    ],
    # Top-of-stack read-only consumer layer: reads persisted CraftProfiles and
    # answers grounded queries. It may consume every analytical domain but must
    # not import the quarantined legacy mission-inference code.
    "query": [
        "src/skywatcher/query/**/*.py",
    ],
}

# tools/satim_engine/ and tools/satim_route_findings/ are SATIM-family
# standalone CLI packages (own pyproject.toml, own tests) but are excluded
# from the boundary walk: neither imports any code from this repo (only
# stdlib/pandas/pyyaml), so they cannot violate the boundary and including
# them would only add noise. See docs/MODULE_SPEC_SATIM.md.

ALLOWED_IMPORTS: dict[str, set[str]] = {
    "core": {"core"},
    # RLSM is the screen-reading layer under every analytical bucket.
    "rlsm": {"core", "rlsm"},
    "satim": {"core", "rlsm", "satim"},
    "fpim": {"core", "rlsm", "fpim"},
    "corrim": {"core", "rlsm", "satim", "fpim", "ocean", "corrim"},
    "ocean": {"core", "ocean"},
    # fr24_ingest may consume Core utilities plus the SATIM/FPIM fr24 helpers it
    # orchestrates (OCR + flight reconstruction). Like CORRIM it is an
    # integration tier, but for ingestion rather than correlation scoring.
    "fr24_ingest": {"core", "rlsm", "satim", "fpim", "fr24_ingest"},
    "legacy": {"core", "rlsm", "satim", "fpim", "corrim", "legacy"},
    # query consumes analytical outputs from any domain but not legacy.
    "query": {"core", "rlsm", "satim", "fpim", "corrim", "query"},
}

MODULE_IMPORT_EXCEPTIONS: dict[str, set[str]] = {
    "src/skywatcher/core/readiness_engine.py": {"satim"},
}

# Pre-reorg root-level and pipeline/ modules are now thin backward-compat
# shims that only re-export from their bucket's canonical new location (see
# each shim's own docstring). They carry no logic of their own, so they are
# excluded from MODULE_BOUNDARIES's file walk — but code that imports a shim
# is really depending on that shim's target bucket, so shim dotted-module
# names are mapped here to let tests/test_module_boundaries.py catch a
# cross-boundary import made *through* a shim, not just a direct one.
SHIM_MODULE_BUCKETS: dict[str, str] = {
    "prii_readiness_engine": "core",
    "pipeline.rlsm_ontology_gate": "core",
    "pipeline.normalize_locations": "core",
    "pipeline.normalize_missions": "core",
    "pipeline.normalize_operators": "core",
    "pipeline.db_utils": "core",
    "aircraft_intelligence": "fpim",
    "gis_intelligence": "corrim",
    "ilap_airspace_bridge": "corrim",
    "aasb_airspace_bridge": "corrim",
}
