# Module Spec: RLSM

## Role

Screen-state mining only. RLSM (Restricted/Lossless Screenshot Mining) reads
what a map-app screenshot *displays*. That covers:

- UI chrome and zones;
- OCR text, word boxes and panel fields;
- place labels, map icons and the selected aircraft marker;
- the georeference that ties screen pixels to ground.

Every value keeps its provenance. RLSM does not analyse the ground imagery
under the UI (that is SATIM) and does not interpret flight tracks or aircraft
behaviour (that is FPIM). It is the layer the analytical groupings consume:
SATIM uses RLSM masks to separate UI from ground, FPIM uses RLSM fields and
markers, and the FR24 ingest tier orchestrates RLSM runs.

RLSM imports only Core. Every other analytical bucket may import RLSM; RLSM
imports none of them. This is enforced by `tests/test_module_boundaries.py`
(`test_rlsm_imports_no_analytical_bucket`) through the `rlsm` bucket in
`src/skywatcher/core/module_boundaries.py`.

## In scope

The modules are classified in place under `fr24/`. Their planned package is
a new src/skywatcher/rlsm package (see [the imagery ecosystem
plan](IMAGERY_ECOSYSTEM.md#reorganization-plan)).

| Path | Responsibility |
|---|---|
| `fr24/ui_segmenter.py`, `fr24/rlsm_zones.py`, `fr24/rlsm_preprocess.py`, `fr24/rlsm_frame_artifacts.py` | UI segmentation and app chrome; portrait/landscape zones; zone preprocessing; frame, map-state and GUI-artifact observations. |
| `fr24/rlsm_ocr.py`, `fr24/rlsm_ocr_parallel.py`, `fr24/rlsm_ocr_strict.py`, `fr24/rlsm_ocr_certified.py`, `fr24/rlsm_wordboxes.py`, `fr24/rlsm_partial_extract.py` | Corpus OCR runners (serial, parallel, strict, certified), word-level boxes and partial-frame extraction. |
| `fr24/ocr_probe.py`, `fr24/ocr_parse.py`, `fr24/ocr_fusion.py`, `fr24/ocr_analysis_vector.py`, `fr24/region_ocr.py`, `fr24/region_parse.py` | FR24 panel region OCR, field parsing and multi-pass fusion. |
| `fr24/rlsm_extractors.py`, `fr24/rlsm_extractors_certified.py`, `fr24/rlsm_provenance.py` | Structured extraction from stored OCR, with field-level provenance. |
| `fr24/rlsm_icons.py`, `fr24/rlsm_icons_certified.py`, `fr24/rlsm_standalone_icons.py`, `fr24/rlsm_standalone_icons_certified.py` | Adjacent and standalone map/GUI icon detection. |
| `fr24/rlsm_aircraft_markers.py` | Fail-closed selected-aircraft glyph localization ([spatial truth contract](RLSM_AIRCRAFT_SPATIAL_TRUTH.md)). |
| `fr24/rlsm_playhead.py` | Per-image map boundary, flight-track mask and aircraft-icon test, and the playhead guard: panel altitude, speed and clock attach to the visible ground only when the icon is confirmed there, otherwise `PANEL_NOT_AT_VIEWPORT`. |
| `fr24/rlsm_gazetteer.py`, `fr24/zone_label_harvest.py`, `fr24/rlsm_geo_anchors.py`, `fr24/rlsm_anchors.py` | GNIS gazetteer for map labels, endpoint place-name harvest, geo-anchors and calibration anchors. |
| `fr24/rlsm_georeference.py`, `fr24/rlsm_spatial_schema.py` | Evidence-gated screenshot and aircraft georeferencing and the spatial-truth schema. |
| `fr24/rlsm_pipeline.py`, `fr24/rlsm_intelligence_pipeline.py`, `fr24/rlsm_intelligence_pipeline_v2.py`, `fr24/rlsm_intelligence_audit.py`, `fr24/rlsm_intelligence_audit_v2.py`, `fr24/rlsm_intelligence_export.py` | The corpus pipeline (`./run-rlsm.sh`), screenshot-intelligence pipeline and certification, deterministic export. |
| `fr24/rlsm_source_availability.py`, `fr24/rlsm_source_reconcile.py`, `fr24/rlsm_coverage.py`, `fr24/rlsm_export.py`, `fr24/rlsm_cave_search.py` | Source availability and reconciliation, coverage, export and provenance-aware corpus search. |
| `scripts/rlsm_*.py` (except the scripts under "Misnamed scripts" and `scripts/rlsm_normalize_takeout.py`, which is FR24 ingest custody), `scripts/sync_rlsm_calibration.py`, `scripts/skywatcher_ocr_registry_validation_pass.py` | OCR recovery passes, unlabeled-feature and icon passes, and corpus operations. Scripts sit outside the boundary walk; the [ecosystem registry](IMAGERY_ECOSYSTEM.md) assigns them. |

## Guardrails

- A screen value is an observation of what the app drew, not of the world. A
  map label is not the imaged feature, an aircraft icon is not an aircraft in
  the imagery, and a drawn track is not ground evidence.
- OCR, word boxes and fields keep their source pixels and recovery pass. A
  value recovered by a later pass (text mining, Levenshtein) never overwrites
  the original observation silently.
- Georeference is published only when it is evidence-gated. A label position
  is not an aircraft position.
- Model-vision results (`src/skywatcher/ai_imagery/vision_result_ingest.py`)
  land in append-only RLSM linkage rows (`vision_field_provenance`) with a
  provenance ID per field, as their own lane beside pixel and OCR evidence.

## Out of scope

- Ground features, imagery artifacts and land cover (SATIM). SATIM consumes
  RLSM's UI masks; RLSM does not classify what lies under them.
- Flight-track extraction, vectorization, fusion and behaviour (FPIM).
  `fr24/rlsm_flight_track.py` and `fr24/rlsm_flight_track_certified.py` are
  classified FPIM despite their prefix.
- Mixed screen-plus-semantic POI claims: `fr24/rlsm_unlabeled.py` is
  quarantined in `legacy`.
- Aircraft or operator behaviour analytics, intent or forecasting.

## Misnamed scripts

The following scripts carry the `rlsm_` prefix but read no pixels:

- `scripts/rlsm_spatial_map.py`
- `scripts/rlsm_network_graph.py`
- `scripts/rlsm_route_inference.py`
- `scripts/rlsm_change_detection.py`
- `scripts/rlsm_predictive.py`

They analyse sightings by aircraft and operator: co-occurrence networks,
route inference, month-over-month change and a forecast watchlist. That work
belongs to FPIM, and to CORRIM where it combines domains. The ecosystem
registry marks them `RECLASSIFY → FPIM` for phase 1. The forecast and
watchlist must be reviewed against the frozen no-intent ontology before any
further use.

Two other scripts, `scripts/extract_satim_l3_panel_fields.py` and
`scripts/build_satim_l3_predictions.py`, are the reverse case: they read FR24
panel fields, which is RLSM work, and are marked `RECLASSIFY → RLSM`.

## Backward compatibility

Phase 0 moves no file: every import path is unchanged. When phase 3 moves the
modules into that package, the old `fr24/` paths stay as re-export
shims recorded in `SHIM_MODULE_BUCKETS`, as the earlier Core/SATIM/FPIM/CORRIM
reorganization did.
