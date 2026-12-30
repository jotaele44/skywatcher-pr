# GIS viewer API

GIS functionality for the dashboard map: a layer catalog, identify, search,
polygon query with a time range, export, and three airspace analyses (time in an
area, a what-if zone, aircraft relations). The contracts are authored in
spiderweb-pr and mirrored here unchanged; this repository supplies the layers and
the aviation-specific analyses.

All routes are mounted under `/api` (`server/backend/main.py`), so the dashboard
reaches them through the same `/api` base as every other call.

## Contracts

| Document | Schema |
|---|---|
| `gis-layer-catalog/1.0` | `schemas/gis_layer_catalog_v1.schema.json` |
| `gis-query/1.0` | `schemas/gis_query_v1.schema.json` |
| `gis-scenario-result/1.0` | `schemas/gis_scenario_result_v1.schema.json` |

The three schemas and `src/skywatcher/gis_query.py` are byte-identical to the
spiderweb-pr copies. `server/backend/gis_api.py` differs by one import line. Change
them in spiderweb-pr first. An area of interest is
`{"type": "point"|"radius"|"bbox"|"polygon"|"geojson", ...}`; a polygon is
`{"type": "polygon", "geojson": <GeoJSON Polygon>}`. A bare GeoJSON Polygon is
rejected with 422.

## Layers

`configs/gis_layer_catalog.json` is the source of truth; `src/skywatcher/gis_catalog.py`
builds the served document and `server/backend/gis_wiring.py` loads each layer.
Every layer is also served as GeoJSON at `GET /api/gis/layers/{layer_id}.geojson`.

| Layer | Data | Access |
|---|---|---|
| `observations` | the committed synthetic package (`synthetic: true`, 2 rows) | PUBLIC |
| `rlsm_aircraft_positions` | FR24 screenshot positions; carries `position_error_m` | RESTRICTED |
| `airports` | 19 airports and landing sites | PUBLIC |
| `restricted_zones` | modelled infrastructure buffers, not official airspace | PUBLIC |
| `corridors` | modelled flight corridors | PUBLIC |
| `adsb_tracks` | ADS-B tracks from `data/skywatcher.db` | RESTRICTED |
| `imported_tracks` | track files imported in Flight Archive → Track files (CSV/KML/KMZ/GPX), one LineString per track, from `data/skywatcher.db` | RESTRICTED |
| `aircraft_relations` | nearest airport and containing corridor, per aircraft | RESTRICTED |
| `observation_density` | observations per municipio | PUBLIC |
| `municipios` | municipio boundaries | PUBLIC |
| `n400ah_tracks` | blocked: only ingestion receipts are committed, no point geometry | RESTRICTED |

A layer whose backing data is missing reports `data_available: false` and returns an
empty result. That is the normal state of `adsb_tracks`, `imported_tracks`,
`rlsm_aircraft_positions` and `aircraft_relations` on a checkout without
`data/skywatcher.db` or the RLSM database (`imported_tracks` also until a track file
is imported); it does not mean no aircraft flew. Export is allowed only for PUBLIC
layers (403 otherwise).

## Endpoints

Producer-agnostic (`server/backend/gis_api.py`):

- `GET /api/gis/catalog`
- `GET /api/gis/identify?lon=&lat=&tol_m=&layers=` — features at a point, plus the
  containing municipio and the modelled zones and corridors that contain it.
- `GET /api/gis/search?q=` — accent-insensitive text search over each layer's
  `search_fields`, plus coordinate parsing (`SJU`, `TJSJ`, `18.4394, -66.0012`).
- `POST /api/gis/query` — features inside an area, optionally within `time_range`.
- `POST /api/gis/export` — GeoJSON or CSV of a query, PUBLIC layers only.

Skywatcher-specific (`server/backend/gis_wiring.py`, analysis in
`src/skywatcher/gis_airspace.py`):

- `POST /api/gis/tracks/aoi` — for each ADS-B aircraft, when it entered and left the
  area and how long it stayed. Crossings are located by bisection on the straight
  segment between two samples, with time interpolated linearly. A segment whose
  samples are both outside but which clips the area is counted in
  `transits_between_samples` with no duration, because the samples cannot say how
  long. The result is `COMPUTED` and reports `source_available`. Two samples more
  than 20 minutes apart are not joined: nobody knows where the aircraft was.
  Without a `time_range` it covers the last 24 hours. When there are more samples
  than one answer can hold, every aircraft is thinned evenly, none is left out,
  and `sampling` says how much.
- `POST /api/gis/scenario` — a what-if zone: which recorded aircraft and observations
  fall inside a drawn area, as a `gis-scenario-result/1.0` document. It is always
  `HYPOTHESIS`, `persisted: false`, and states that it is a retrospective geometry
  test, not an airspace rule or a finding about any operator. It notes when it
  includes synthetic observations or when no tracks were available.
- `GET /api/gis/features/{layer_id}/{feature_id}/history` — timeline for an ADS-B
  aircraft, an RLSM aircraft, or an observation.

Aircraft relations are spatial: a nearest-airport line uses `method: proximity` and
a corridor line uses `method: containment`, each with its distance. They are not
dependencies or attributions.

## Map views

The map tools belong to the shared map's evidence views (Observations, Routes,
Airports, Aircraft Spatial Truth; see [ADR-0004](adr/0004-shared-map-views.md)).
The Command Dashboard no longer has a map. The **GIS** toggle in a view's bar
(`PuertoRicoMapShell.jsx`, the host of the map tools) opens a panel with
`GisViewerControls.jsx` (search, home/back/forward extent, scale bar, cursor
coordinates, per-layer opacity, save view to URL, bookmarks, print) and
`GisAnalysisPanel.jsx` (Identify, Polygon query with a UTC time range, Time in
area, What-if zone). Helpers are in `frontend/src/lib/gis/`; `airspaceApi.js` is
the client for the skywatcher-specific routes and the rest mirror spiderweb-pr.

The **Layers** panel's **Imported tracks** toggle fetches the `imported_tracks`
layer and draws it on the evidence map: solid where every point carries a source
time, dashed for untimed or partly timed paths. The layer draws at most 200,000
points over all tracks and 20,000 for one track: a bigger track is evenly thinned
(first and last points kept), says `simplified` with its `rendered_point_count`,
and the map's status line counts those tracks. Every track is drawn unless even two
points each would exceed the budget. The per-import GeoJSON export is never
thinned. A link to
`/routes?imported_track=<track_id>` (the **Open on map** action of Flight Archive →
Track files) turns the layer on and fits the map to that track. The layer's own API
(upload, provenance, original bytes, GeoJSON export, corpus candidates) is
`/api/tracks/imported` in `server/backend/track_import_router.py`.

Hovering a pin, or clicking a pin, zone, corridor or imported track, opens the pin information
panel (see [GIS_ROADMAP.md](GIS_ROADMAP.md)); it shows records the view already
holds and calls none of these routes. While an analysis tool (Identify, Polygon
query, Time in area, What-if zone) or a spatial tool is active, map clicks belong
to that tool and open no panel.

## Tests

`tests/test_gis_query.py`, `tests/test_gis_catalog.py`, `tests/test_gis_airspace.py`
(including an exact 150 s crossing), `tests/test_gis_api.py`, `tests/test_track_import_api.py`
(the `imported_tracks` layer against the track import API),
`frontend/src/components/skywatcher/PuertoRicoMapShell.importedTracks.test.jsx`,
`frontend/src/lib/gis/*.test.js` and
`frontend/src/components/skywatcher/GisAnalysisPanel.test.jsx`.
