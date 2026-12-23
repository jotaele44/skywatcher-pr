# Module Spec: SATIM

## Role

Terrain and imagery context only. SATIM classifies visual/geometric artifacts
and visible scene features in screenshots and satellite/aerial imagery. It owns
image provenance, registration, image-production artifacts, terrain/landcover
observations, multi-epoch imagery tests, and bounded visual candidates. It
contains no flight-behavior or mission/purpose logic. It imports Core and RLSM
(screen-state masks, see `docs/MODULE_SPEC_RLSM.md`); it must not import FPIM or
CORRIM.

This file describes current implementation ownership. The canonical visual
reasoning decision surface is defined by
`docs/architecture/VISUAL_REASONING_CANONICAL_SPEC_v0_2.md`.

## In scope

| Path | Responsibility |
|---|---|
| `satim_calibration.py` | Core SATIM calibration engine — conservative promotion and false-positive suppression. |
| `satim_artifact_filter.py`, `satim_tile_seam_classifier.py`, `satim_render_diff.py` | Imagery artifact, seam/mosaic, rendering and image-production assessment. |
| `satim_cut_fill.py`, `satim_water_feature.py`, `satim_road_end.py`, `satim_linear_corridor.py` | Visible earthwork, surface hydrology and geometric scene-feature implementations. Canonical consumers must use only the imagery-derived portions; legacy route/ADS-B linkage outputs are noncanonical compatibility surfaces. |
| `satim_temporal_change.py`, `satim_contradiction_resolver.py`, `satim_ensemble_calibrator.py` | Multi-epoch comparison, contradiction preservation and detector-family calibration/reconciliation. |
| `satim_fit.py`, `satim_geometry.py`, `satim_ground_truth.py`, `satim_patchwork.py` | Geometry, fit, reference and patchwork imagery helpers. |
| `satim_visual_route_gap.py` | Legacy mixed visual/route surface retained for compatibility. Any track-behavior interpretation belongs to FPIM; it is not a canonical SATIM visual-reasoning input. |
| `fr24/calibration/**/*.py` | Legacy visual calibration stack. Ownership is determined per function: RLSM owns extraction/OCR primitives, SATIM owns imagery classification/artifact calibration, and FPIM owns route/flight-path interpretation. |
| `fr24/satim_engine.py`, `fr24/satim_engine_core.py` | Legacy integrated visual calibration orchestrator/runner; the filename does not make cross-domain outputs SATIM findings. `fr24/satim_engine_patch_probe.py` is an unreferenced two-line helper in the same bucket, scheduled for deletion. |
| `src/skywatcher/satim/**/*.py` | Canonical SATIM package surfaces, including the artifact taxonomy/pipeline. |
| `src/skywatcher/satim/paths/` | Dirt-path (unpaved track) tracing among vegetation: soil-response ribbon detection, skeleton centerlines with termini/junctions, occlusion bridging reported as inferred, a JSON result (`schemas/satim_dirt_path_trace_v0_1.schema.json`), an overlay renderer, and imagery-only signals for `satim_linear_corridor.py`. Served by `POST /api/satim/dirt-paths` (`server/backend/satim_paths_router.py`, write-guarded, stores nothing) and the **Dirt-Path Tracer** page (`/satim/dirt-paths`, `frontend/src/pages/DirtPathTracer.jsx`). |
| `src/skywatcher/satim/scene_sweep/` | Scene sweep: an unprompted inventory of notable ground features. Builds one fixed, versioned vision-model request (`request.py`, `tiling.py`), refuses answers that break `schemas/satim_scene_sweep_v0_1.schema.json`, then tests each claim in code: position, drawn overlays, circular edges, water colour (`checks.py`), and computes relations such as a line crossing a clearing or a route that also reaches another building (`relations.py`). Failed claims are kept and marked. It calls no model provider: the diagnostic, non-production runner is `server/backend/scene_sweep_executor.py`, and TheHub ADR 0006 still owns production model execution. Thresholds are provisional and stamped by `METHOD_VERSION`. |
| `src/skywatcher/satim/capabilities.py` | Loads, validates and renders the **VAE capability catalog** (`configs/visual_reasoning/satim_vae_capability_catalog_v0_1.json`, schema `schemas/satim_vae_capability_catalog_v0_1.schema.json`): every visual element the engine should identify, with required evidence, negative controls, forbidden implications and honest implementation status. Human-readable copy: [`docs/SATIM_VAE_CAPABILITY_CATALOG.md`](SATIM_VAE_CAPABILITY_CATALOG.md) (generated; do not hand-edit). |
| `src/skywatcher/satim/landscape/` | Generic landscape morphology, empirically calibrated agricultural-mosaic candidates, complete competing-class vectors, benchmark gates, and provisional image-pixel field segmentation. This package is SATIM-only and may not consume flight behavior, route proximity, operator identity, or CORRIM findings. |

Also SATIM-family, but excluded from the boundary AST walk because neither
imports repository implementation code (only declared standalone dependencies):

- `tools/satim_engine/` — standalone installable package, own CLI/tests.
- `tools/satim_route_findings/` — standalone read-only report generator.

## Landscape and agricultural guardrails

- Surface appearance and land-use candidate classification are separate records.
- `COLOR_ONLY`, `CLEARING_ONLY`, and `RECTANGLE_ONLY` never promote agriculture.
- Numeric agricultural thresholds must come from a frozen empirical calibration
  profile; absent calibration fails closed rather than using a literal/default.
- Temporal recurrence is supplementary and never enters the minimum independent
  evidence count.
- Competing classes are retained in full. An unevaluated class has a `null` score,
  not zero. Tied top evidence remains `REVIEW_UNRESOLVED`.
- Field segmentation is visible image-pixel geometry. It is not cadastral parcel
  identity, crop identity, ownership, operator identity, or legal land-use identity.
- Production promotion requires both `VALIDATED` calibration and an independently
  closed benchmark with zero unexplained holdout residue.

## Dirt-path tracing guardrails

- A traced path is a `DIRT_PATH_CANDIDATE` in image-pixel coordinates. It is not
  a confirmed road, legal right of way, ownership, access, use frequency or
  purpose, and every result carries `review_required: true`.
- Spans bridged across canopy occlusion are reported in `inferred_spans_px` and
  lower `observed_fraction`; they are never presented as observed track.
- Corridor signals the tracer cannot observe (utility assets, drainage,
  recurrence) are omitted rather than set to zero.
- All output-affecting constants are stamped into each result under
  `method_constants` with the `method_version`.

## Out of scope

- Flight-path tracing, trajectory/behavior detection, route gaps as behavioral
  evidence, or POI enumeration (FPIM).
- Correlation scoring or fusing SATIM findings with FPIM output (CORRIM).
- Mission, purpose, intent, wrongdoing, target selection, access rights, or
  operational significance from imagery.
- Treating route proximity, ADS-B gaps, recurrence, or aircraft identity as
  support for a visual feature's physical identity.
- Treating low artifact likelihood as affirmative proof that a candidate is a
  true surface feature.
- Unbounded facility-purpose inference. The separately governed v2.1 bounded
  `DUAL_USE_FUNCTION_CANDIDATE` channel is not expanded by the landscape classifier.

## Canonical visual-reasoning guardrails

The following are binding for new/refactored SATIM visual logic:

- visible anomaly != digital artifact;
- digital artifact != real-world object;
- dark region != shadow and dark region != water;
- seam != physical boundary and seam != manipulation;
- generated/inpainted/super-resolution pixels != observed evidence;
- bare ground/exposed rock != quarry;
- visual quarry != legal mine/operator identity;
- portal-like visible feature != underground-facility identity;
- text/name/proximity/nearest != exact location or identity;
- missing != zero/false/negative evidence;
- an evidentiary tie remains unresolved/review.

Numerical detector weights and confidence cutoffs embedded in legacy modules
remain candidate/calibration values unless a versioned validation artifact
promotes them. They must not be treated as universal confidence semantics.

## Legacy compatibility surfaces requiring adapters

The following existing outputs are retained for backward compatibility but are
not valid direct inputs to the canonical visual-reasoning control plane:

- `satim_cut_fill.build_p_route_confidence_patch`;
- `satim_road_end.build_p_route_confidence_patch`;
- `satim_water_feature.build_p_route_confidence_patch`;
- route/ADS-B linkage fields inside SATIM scene-feature scores;
- semantic ground-feature output from `fr24.rlsm_unlabeled`;
- any mission/intent inference surface.

Vector 2 records these as compatibility debt rather than deleting them before
callers and replay behavior are fully accounted for.

## Boundary-maintenance invariant

Every root-level `satim_*.py` implementation file must be explicitly classified
by `src/skywatcher/core/module_boundaries.py` or be listed in a named exception.
The boundary manifest is not allowed to silently lag newly added SATIM modules.
