# Module Spec: CORRIM

## Role

Correlation scoring and evidence fusion only. CORRIM is the *only* module
permitted to combine SATIM's (terrain/imagery) and FPIM's (flight-path/
behavior/POI) outputs, and the watcher components' records
([ADR-0008](adr/ADR-0008-watcher-components.md)). It imports Core, SATIM, FPIM and
`ocean`.

## In scope

| Path | Responsibility |
|---|---|
| `src/skywatcher/corrim/gis_intelligence.py` | Puerto Rico infrastructure graph, corridor analysis, heatmap generation, anomaly detection. |
| `src/skywatcher/corrim/ilap_airspace_bridge.py` | Exports POI/corridor candidates as GeoJSON for ILAP/Spiderweb, scored against infrastructure alignment. |
| `src/skywatcher/corrim/aasb_airspace_bridge.py` | Airport-node edge export for AASB/UGCN integration. |
| `src/skywatcher/corrim/scene_context.py` | Pairs a checked SATIM scene sweep with the drawn flight track, logged captures of the aircraft and AguaYLuz utility records. Groups related features into sites and orders them by review salience, which is not a probability; a flight track alone adds zero. Redacts exports for anything not clearly non-residential. There is no owner or resident lookup. Known limit: uploaded images are not positioned, so the Scene Sweep page reports `UNLOCATED` or `NO_COVERAGE` for utility records, never `MATCH` or `NO_MATCH`. |
| `src/skywatcher/fusion/anomaly_scoring.py` | Scores current vs. historical baselines, by daily rate when both sides give their time span and by raw count otherwise (`ratio_basis` says which); explicitly `operator_action: review_context_only`, `live_tracking: False`, `operational_cueing: False`. |
| `src/skywatcher/fusion/historical_baselines.py` | Counts per corridor and domain, with the days they cover and a daily rate. |
| `src/skywatcher/fusion/cross_domain_overlap.py` | Finds air and maritime records close in time and place. Confidence runs from 0 at the limits of the window to 1; the weights are unvalidated review weights. |
| `src/skywatcher/fusion/coastal_corridor_index.py` | Attaches the nearest corridor that contains a point. A record without a usable position gets none. |

## Out of scope

- Classifying imagery/terrain content directly (SATIM).
- Extracting or vectorizing flight tracks directly (FPIM).
- **POI/footprint gazetteer matching** (`correlate_point_to_footprints`) —
  this lives in FPIM (`src/skywatcher/correlation/footprint_proximity.py`);
  CORRIM consumes its output (a POI-proximity list), it does not compute it.
- Intent/purpose inference of any kind.

## Backward compatibility

`gis_intelligence.py`, `ilap_airspace_bridge.py`, and `aasb_airspace_bridge.py`
at their original root paths are thin re-export shims over the modules
above. `ilap_airspace_bridge.py`'s internal dependency on
`gis_intelligence.PuertoRicoInfrastructure`/`haversine_nm` was repointed to
the new `skywatcher.corrim.gis_intelligence` location; its own public
surface (`ILAPAirspaceBridge`, `CONFIDENCE_WEIGHTS`, etc.) is unchanged.
