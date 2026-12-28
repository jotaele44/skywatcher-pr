# Module Spec: CORRIM

## Role

Correlation scoring and evidence fusion only. CORRIM is the *only* module
permitted to combine SATIM's (terrain/imagery) and FPIM's (flight-path/
behavior/POI) outputs. It imports Core, SATIM, and FPIM.

## In scope

| Path | Responsibility |
|---|---|
| `src/skywatcher/corrim/gis_intelligence.py` | Puerto Rico infrastructure graph, corridor analysis, heatmap generation, anomaly detection. |
| `src/skywatcher/corrim/ilap_airspace_bridge.py` | Exports POI/corridor candidates as GeoJSON for ILAP/Spiderweb, scored against infrastructure alignment. |
| `src/skywatcher/corrim/aasb_airspace_bridge.py` | Airport-node edge export for AASB/UGCN integration. |
| `src/skywatcher/corrim/scene_context.py` | Pairs a checked SATIM scene sweep with the drawn flight track, logged captures of the aircraft and AguaYLuz utility records. Groups related features into sites and orders them by review salience, which is not a probability; a flight track alone adds zero. Redacts exports for anything not clearly non-residential. There is no owner or resident lookup. Water tanks come from AguaYLuz `data/hydro/features_tank.jsonl`, read from beside the file set in `AGUAYLUZ_UTILITY_ASSETS`; other classes come from that file. A match means a record within 250 m, not an identity: in the December 2026 records about 3% of Puerto Rico's land is that close to a listed tank. No match is weak evidence too, because most private and industrial tanks are not listed. Until a person sets a map position the lookup reports `UNLOCATED`. Exports keep only the lookup status, because a record's id or distance would reveal the place. |
| `src/skywatcher/corrim/map_position.py` | Positions a north-up screenshot from two points a person recognised. Refuses points that are off the map, outside Puerto Rico, too close together or inconsistent with north-up. Coordinates are used for one request and never stored, reported or exported. |
| `src/skywatcher/fusion/anomaly_scoring.py` | Scores current vs. historical baselines; explicitly `operator_action: review_context_only`, `live_tracking: False`, `operational_cueing: False`. |
| `src/skywatcher/fusion/historical_baselines.py` | Historical baseline data for anomaly scoring. |
| `src/skywatcher/fusion/cross_domain_overlap.py` | Finds overlaps across data domains. |
| `src/skywatcher/fusion/coastal_corridor_index.py` | Coastal corridor indexing for correlation. |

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
