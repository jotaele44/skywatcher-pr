# GIS capability roadmap

## Shipped

The evidence map (layers in `frontend/src/map/evidenceLayers.js`, tools hosted by
`frontend/src/components/skywatcher/PuertoRicoMapShell.jsx`) is drawn on the one
shared, full-window map ([ADR-0004](adr/0004-shared-map-views.md)) for the
Observations, Routes, Airports and Aircraft Spatial Truth views. It is a MapLibre GL map, replacing the earlier hand-rolled SVG/`projectToShell`
projection. It renders:

- Observations, airports, and infrastructure assets as GeoJSON Point layers
  (from props, converted client-side).
- Restricted-airspace zones and flight corridors (`gis_intelligence.py`'s
  `PuertoRicoInfrastructure` / `CorridorAnalyzer`) as real buffered GeoJSON
  Polygons, served by `server/backend/main.py`'s `/api/geo/infrastructure.geojson`
  and `/api/geo/corridors.geojson` — previously these existed only as
  lat/lon+radius and start/end+width tuples used for internal anomaly-detection
  math, never rendered.
- An observation density heatmap (`/api/geo/observations/heatmap.geojson`,
  wired to `HeatmapGenerator`), toggleable alongside the point layer.
- Per-aircraft ADS-B tracks as GeoJSON LineStrings
  (`/api/geo/tracks/{icao24}.geojson`), reusing the same track-building logic
  (`_line_string()`) as the Spiderweb bridge export. This degrades to an empty
  FeatureCollection when no ADS-B poller has run yet (the normal diagnostic
  state) rather than erroring.
- Imported track files (CSV/KML/KMZ/GPX uploaded in Flight Archive → Track files)
  as GeoJSON LineStrings from the `imported_tracks` GIS layer, behind the Layers
  panel's **Imported tracks** toggle: solid where every point is timed, dashed
  otherwise. `/routes?imported_track=<track_id>` turns the layer on and fits the
  map to that track. Tracks over the layer's point budget are drawn evenly thinned and
  say so; the per-import GeoJSON export has every point.
- A GIS viewer API and analysis tools over those layers (`/api/gis/*`): a layer
  catalog, identify, search, polygon query with a time range, export, time-in-area
  for ADS-B tracks, a what-if zone scenario (always `HYPOTHESIS`) and aircraft
  relations (nearest airport, containing corridor). The map's **GIS** toggle exposes
  them. See [GIS_VIEWER_API.md](GIS_VIEWER_API.md).
- A pin information panel (`frontend/src/components/pin-info/`). Hovering an
  observation, airport or infrastructure pin previews its whole record at once,
  on the side of the free map area with fewer pins, unless the panel there would
  cover the hovered pin (then on the other side; a preview keeps to half of a
  narrow map); clicking a pin, a restricted zone, a flight corridor or an
  imported track opens the full panel, on the preview's side unless the wider full panel would cover the
  clicked pin there. On a phone it is a bottom sheet clear of the chrome. The
  panel lists every field
  with its data type, the content previews and the sources, scrolls, and steps
  through pins that overlap (arrows, a dropdown, or the arrow keys). It shows the
  row the view handed over or the polygon or track the backend sent, not the map
  feature, which loses null and nested values. Polygons and lines have no hover preview;
  nothing previews or opens while a spatial or GIS tool is drawing; changing
  view closes it.

## Deferred: SATIM raster layer

The SATIM satellite-imagery classification pipeline (`satim_*.py`) scores
pixel-space grid cells (`schemas/pr_grid_cell.txt`: a 256×384 pixel grid,
classified `Water_or_Empty` / `Gridline_Dominant` / `Coastline_or_Land`) but
those cells are not yet bound to real-world coordinates. Real lat/lon only
enters via `schemas/satim/satim_gis_join_ledger.schema.json` and the
dependency-free bbox helper in
`tools/satim_engine/src/satim_engine/plugins/gis_geometry.py`.

Serving SATIM output as a map raster/tile layer requires a georeferencing pass
(pixel↔lat/lon calibration per source screenshot) before it can be exposed as
a `raster` MapLibre source. That calibration work is tracked separately and is
out of scope for the GIS-visualization work described above.
