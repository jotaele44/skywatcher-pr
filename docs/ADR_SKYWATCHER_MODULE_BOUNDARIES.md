# ADR: Skywatcher Module Boundaries (Core / SATIM / FPIM / CORRIM)

## Status

Accepted.

## Decision

Skywatcher's internal logic is organized into four explicit boundaries:

- **Core** — orchestration, runtime contracts, and shared static registries
  (readiness/ontology gating, normalization helpers, known-operator and
  airspace-footprint reference data, geometry and visual-detection
  primitives). Importable by anyone; imports only stdlib/third-party.
- **SATIM** — terrain and imagery context only (screenshot/satellite
  calibration, tile-seam/boundary classification). Imports Core; must not
  import FPIM or CORRIM.
- **FPIM** — flight path and behavior context only, including tracing a
  flight path against a static POI (point of interest) gazetteer — any
  geographical point, natural or manmade, of interest to humans, regardless
  of the POI's relevance/correlation to the aircraft. Imports Core; must not
  import SATIM or CORRIM.
- **CORRIM** — correlation scoring and evidence fusion only. The *only*
  module permitted to combine SATIM's and FPIM's outputs.

A fifth bucket, **legacy**, quarantines pre-existing logic that performs
intent/purpose inference. It is importable only via its own backward-compat
shim and must never be imported by Core/SATIM/FPIM/CORRIM.

The boundary is enforced by a manifest (`src/skywatcher/core/module_boundaries.py`)
and a stdlib-`ast`-based test (`tests/test_module_boundaries.py`) — no new
dependency was introduced (see Rejected Options).

## Rationale

This reorg was prompted by three concrete, pre-existing cross-boundary
imports discovered by tracing the actual import graph (not just the file
layout), plus one pre-existing intent-inference module that contradicts the
codebase's own evidence-preservation posture:

1. `satim_geometry.py` (terrain/imagery) imported `haversine_m` from
   `skywatcher.correlation.footprint_proximity` — a generic geodesy helper
   embedded in what became FPIM/CORRIM territory. Fixed by promoting
   `haversine_m`/`EARTH_RADIUS_M` to `skywatcher.core.geo_utils`.
2. `fr24/calibration/l2_route_calibration.py` (SATIM) imported
   `COLOR_RANGES`/`MIN_ROUTE_PIXELS` from `fr24.route_extractor` (FPIM)
   inside a `try/except` with a duplicated hardcoded fallback — a latent bug
   masking import failures. Fixed by promoting the constants to
   `skywatcher.core.route_visual_constants` and dropping the duplicate
   fallback.
3. `fr24/calibration/l4_registry_audit.py` (SATIM) imported `KNOWN_OPERATORS`
   from `aircraft_intelligence` (FPIM). Fixed by promoting the dict to
   `skywatcher.core.known_operators`.
4. `aircraft_intelligence.py`'s `FlightMissionAnalyzer._deduce_mission()`
   performs heuristic "why is this flying" mission scoring (callsign +
   duration + altitude + speed against named mission categories). This
   contradicts `pipeline/rlsm_ontology_gate.py`'s `do_not_assume_intentional`
   guardrail, `skywatcher.fusion`'s `operational_cueing: False` posture, and
   the explicit requirement that no module in this pipeline infer intent or
   operational purpose. It is unused anywhere else in the repository, making
   it low-risk to quarantine rather than delete (preserving backward
   compatibility for the existing import path).

Each of the first three violations followed the same shape: a
domain-neutral shared primitive (a math function, a color-threshold table, a
ground-truth dict) had been embedded inside a domain module it didn't belong
to. In every case the fix was to promote the primitive to Core and have both
sides import it from there — never from each other.

**Known, narrow, intentional exception**: `skywatcher.core.readiness_engine`
reads SATIM's calibration status report
(`fr24/calibration/readiness_adapter.py`) to fold it into Core's own
readiness aggregation contract, alongside the PRII integration report. This
is a "consume a status artifact for aggregation" relationship — Core reading
a domain's summary status, the same way it already reads
`integration_report.json` — not a "combine evidentiary outputs" relationship.
CORRIM's exclusive role remains combining SATIM's and FPIM's *analytical*
outputs (imagery findings + flight-path/POI evidence) for correlation
scoring. This exception is recorded explicitly in
`MODULE_IMPORT_EXCEPTIONS` and enforced (not silently allowed) by the
boundary test.

**POI clarification**: a POI is any geographical point, natural or manmade,
of interest to humans — independent of whether it turns out to be relevant
to a given aircraft. FPIM's job is to trace a flight path and enumerate
every POI along or near it, unfiltered; `src/skywatcher/correlation/footprint_proximity.py`
was reclassified from an earlier CORRIM assignment into FPIM once tracing
its actual imports confirmed it only matches path points against a static
gazebo/footprint reference (`skywatcher.registry.airspace_footprints`, now
Core) and never touches SATIM's imagery output. CORRIM's role is unchanged:
it is the only module that would combine that FPIM output with SATIM's
imagery-derived findings.

## Required Sequence

1. **Core extraction** — move orchestration/contract logic
   (`prii_readiness_engine.py`, `pipeline/rlsm_ontology_gate.py`,
   `pipeline/normalize_*.py`, `pipeline/db_utils.py`) into
   `src/skywatcher/core/`, with backward-compat shims left at the old paths.
   Extract `KNOWN_OPERATORS` and FR24 color constants into Core so later
   phases can depend on them cleanly.
2. **SATIM boundary fixes** — fix the three cross-boundary imports above; no
   files physically move; SATIM's bucket is registered in the manifest.
3. **FPIM extraction + quarantine** — move `AircraftProfile`/
   `AircraftIntelligence` into `src/skywatcher/fpim/aircraft_profile.py`;
   quarantine `MissionAnalysis`/`FlightMissionAnalyzer`/`analyze_all_aircraft`
   into `src/skywatcher/legacy/quarantined_mission_inference.py`; shim
   `aircraft_intelligence.py`; reclassify `footprint_proximity.py` into FPIM.
4. **CORRIM consolidation** — move `gis_intelligence.py`,
   `ilap_airspace_bridge.py`, `aasb_airspace_bridge.py` into
   `src/skywatcher/corrim/`, with shims; `skywatcher.fusion` classified
   in place (already clean).
5. **Boundary enforcement, specs, schemas** — add the `ast`-based boundary
   test, module spec docs, and additive JSON Schema contracts for each
   module's output envelope.

## Rejected Options

### Full physical relocation of every SATIM/FPIM file

Rejected. `fr24/calibration/**` and the FPIM-classified `fr24/*.py` files
were already internally cohesive and did not (after the three fixes above)
violate the boundary. Moving ~90 files into new packages would be high
mechanical churn for no architectural benefit, and works against
"adapters over rewrite." They are classified via the manifest instead.

### Deleting `FlightMissionAnalyzer`/`_deduce_mission()` outright

Rejected. This would break backward compatibility for the existing
`aircraft_intelligence.FlightMissionAnalyzer` import path, violating the
requirement to preserve all existing functionality. Quarantining it
(moving it, unchanged, behind an explicit "do not use" module, still
reachable via the old import path) satisfies both the no-intent-inference
requirement for FPIM's *active* surface and backward compatibility.

### Adopting `import-linter` or `grimp` for boundary enforcement

Rejected. Neither is a dependency anywhere in this repo (`pyproject.toml`,
`tools/*/pyproject.toml`), and introducing one for a ~150-line rule set is
unnecessary. A stdlib-`ast`-based test keeps the same "stdlib-only" ethos
already used elsewhere in the codebase (e.g. `fr24/`'s own calibration
harness) and needs no new install step in CI.

## Consequence

```text
SATIM ──┐
        ├──> Core <──┐
FPIM  ──┘            │
                      │
SATIM, FPIM ────> CORRIM   (the only module combining SATIM + FPIM outputs)

legacy (quarantine) <──  aircraft_intelligence.py shim only
                          (no core/satim/fpim/corrim module may import it)
```

Everything else — CI, `federation.json.hub_callable_commands`, existing
import paths, existing tests — continues to work unchanged; the boundary is
additive scaffolding around already-working code, not a rewrite of it.

---

## Revision 2026-07-20 — FR24 ingest ownership + gated mission classification

The FR24 screenshot-processing capability was consolidated into Skywatcher (the
repository-boundary correction that moved it out of `spiderweb-pr`). Two
boundary decisions follow.

### 1. New `fr24_ingest` bucket

`src/skywatcher/fr24/**` is a new module bucket (`fr24_ingest`) that owns the
consolidated FR24 screenshot pipeline (source, identity, OCR, telemetry parsing,
reconstruction, dedup, validation, review, database, export). It is an
integration tier — like CORRIM but for ingestion — and is permitted to import
`core`, `satim`, and `fpim` (the OCR / flight-reconstruction helpers it
orchestrates). It wraps the pre-existing top-level `fr24/*` implementation
modules, which remain the tested implementation.

`ALLOWED_IMPORTS["fr24_ingest"] = {"core", "satim", "fpim", "fr24_ingest"}`.
No `core`/`satim`/`fpim`/`corrim` module may import `fr24_ingest`.

### 2. Mission/intent inference: forbidden → "speculative-until-gated"

The previous posture forbade all mission/intent inference (quarantining
`FlightMissionAnalyzer` under `do_not_assume_intentional`). This is **revised**:
mission classification is now *permitted* but is treated as **highly
speculative** until its supporting evidence score surpasses a high threshold
gate. The gate lives in `src/skywatcher/fr24/mission_classification.py`
(`HIGH_THRESHOLD`, default 0.85). A classification's `status` is
`highly_speculative` unless the evidence strictly exceeds the threshold, in which
case it is `evidence_gated`. The gate **never** emits a "confirmed" verdict.

The legacy heuristic (`skywatcher.legacy.quarantined_mission_inference`) remains
quarantined as-is (it is DB-coupled and pre-dates the gate); any mission label it
produces MUST be passed through the gate before it is exported. Exported bridge
records carry the gated object, never a Skywatcher-confirmed mission fact — so the
no-unfounded-intent principle is preserved by construction.


---

## Revision 2026-09-24 — canonical flight corpus / Master Flight Log

Skywatcher now distinguishes **acquired corpus state** from the analytical
`flights` entity. The Master Flight Log backup is ingested as a corpus/coverage
manifestation, not as reconstructed geometry and not as an anomaly verdict.

The additive tables are:

- `flight_corpus_snapshots` — frozen byte-identified backup snapshots.
- `flight_corpus_snapshot_sources` — deduplicated source path/name manifestations
  for a snapshot, so byte identity does not erase acquisition provenance.
- `flight_corpus_records` — one source-bounded corpus record per imported
  flight-log record, with optional later binding to `flights.flight_id`.
- `flight_source_manifestations` — 0..N CSV/KML/source manifestations attached
  to a corpus record without assuming filename/callsign identity.

The browser adapter recognizes `master-flight-log-backup` version 1 HTML and
promotes only fields with unambiguous source semantics: source flight id,
callsign, point count, epoch start/end, endpoint coordinates, month bucket and
source-manifestation entries. `alt`, `spd`, `dist`, `pr`, `gap`, `gp`, `km` and `rt` were then traced to the
producer implementation before promotion: `alt` is maximum altitude in feet;
`spd` maximum speed in knots; `dist` cumulative haversine track distance in km;
`pr` the percentage of accepted points inside the configured Puerto Rico AOI;
`gap` the longest inter-point gap in seconds; `gp` counts gaps exceeding 120,
300 and 900 seconds; `rt` is KML-derived departure→arrival route text; and `km`
is an interned KML metadata-table index (not a distance). The original compact
record remains preserved unchanged under `raw`.

A metadata-only corpus import never emits map route segments. Track geometry
continues to require CSV/KML/other geometry-bearing evidence.


### Transactional corpus persistence

The Flight Archive persistence path computes SHA-256 over the exact uploaded bytes,
not over a browser-reencoded text representation. Exact-byte reimports reuse the
same snapshot while preserving distinct source manifestations. Record identity is
snapshot-local, so the same logical corpus UID may recur in later snapshots without
forcing two mutable snapshots into one row.

Persistence is fail-closed: snapshot, record, and manifestation counts are verified
inside the transaction before commit; malformed records roll the entire snapshot
back; foreign keys reject orphan records/manifestations; and the browser separates
preview from the explicit persistence action. Persisted snapshots can be read back
through the archive API and loaded into the same Archive/Coverage/Timeline views.

---

## Revision 2026-12-08 — RLSM bucket and in-place classification of `fr24/`

Before this revision, 65 of the 73 top-level `fr24/*.py` modules (excluding
the package marker) sat in no bucket. The boundary test ignored them, so
nothing stopped a screen reader from importing SATIM or FPIM logic. The [imagery ecosystem
registry](IMAGERY_ECOSYSTEM.md) closes that gap without moving any file.

### 1. New `rlsm` bucket

RLSM (Restricted/Lossless Screenshot Mining) is the screen-state layer: UI
segmentation, zones, OCR, panel fields, labels, icons, aircraft markers and
georeference (`docs/MODULE_SPEC_RLSM.md`). It sits below the analytical
buckets.

- `ALLOWED_IMPORTS["rlsm"] = {"core", "rlsm"}`.
- `rlsm` is added to the allowed imports of `satim`, `fpim`, `corrim`,
  `fr24_ingest`, `legacy` and `query`.
- The import graph measured before the change already satisfied this: no
  RLSM module imported SATIM, and the only FPIM imports came from the
  flight-track modules, which are now FPIM.

### 2. Other in-place classifications

- **`fpim`:** `fr24/rlsm_flight_track.py`, `fr24/rlsm_flight_track_certified.py`
  and `fr24/track_vectorizer_strict.py`. These extract and vectorize flight
  tracks, which is FPIM's remit whatever their prefix.
- **`fr24_ingest`:** the `fr24/` corpus operations, review queues, dashboards,
  exporters and the temporal-wave pipeline. They orchestrate RLSM and FPIM
  outputs and analyse no pixels.
- **`satim`:** the unreferenced `fr24/satim_engine_patch_probe.py`, pending
  deletion.

`fr24/__init__.py` stays unclassified. It is the namespace package; giving it a
bucket would assign every `from fr24 import …` to that bucket.

### 3. New invariants

`tests/test_module_boundaries.py` now also asserts that:

- every classified file has exactly one bucket;
- no RLSM module imports an analytical bucket.

`tests/test_imagery_ecosystem_registry.py` asserts that:

- every top-level `fr24/` module has a bucket;
- every imagery file belongs to exactly one registry component;
- the registry's groupings agree with this manifest.

Physical moves into a new src/skywatcher/rlsm package and the other canonical packages
are planned in phases 1–4 of the registry, with re-export shims as in the
original reorganization.

## Amendment: watcher component buckets (2026-12-29)

[ADR-0008](adr/ADR-0008-watcher-components.md) introduces watcher components. The
first, OceanWatcher, is the bucket `ocean` (`src/skywatcher/ocean/`).

- `ALLOWED_IMPORTS["ocean"] = {"core", "ocean"}`.
- `ocean` is added to the allowed imports of `corrim` only, which stays the one
  bucket that combines domains.
- A later land or space component gets its own bucket under the same rule.
