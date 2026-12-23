# Geometry Format Policy v0.1 — Skywatcher

## Boundary

Skywatcher's browser/map boundary remains GeoJSON/MapLibre-compatible. TWKB is not a frontend geometry contract.

Recommended path:

`SOURCE TRACK -> canonical XYZ/XY track -> optional TWKB backend/cache derivative -> decode -> GeoJSON -> MapLibre`

## Admission rules

TWKB is admitted only when all of the following are explicit and verified:

- frozen source track
- CRS
- XY/XYZ/XYM/XYZM dimension
- XY precision and, for XYZ/XYZM, Z precision
- round-trip success
- geometry-type conservation
- validity-state conservation
- vertex-count conservation
- application tolerance >= observed round-trip coordinate error
- independent canonical track retained

Any missing CRS or implicit precision is BLOCKED. Any validity/vertex-count change is FAIL. A passing TWKB derivative remains NONCANONICAL.

## Imported track files

Track files imported in Flight Archive → Track files keep their canonical points in
`imported_track_points` (XY, with raw altitude and its unit beside them) together with
the original file bytes, and reach the map as GeoJSON `LineString`s (XY only) through
`GET /api/gis/layers/imported_tracks.geojson`. Each import records `crs = EPSG:4326` and
how that CRS is known: `format_spec` for KML, KMZ and GPX, whose specifications fix WGS84,
and `assumed_decimal_degrees` for CSV, which states no CRS. A CSV-derived track's CRS is
therefore an assumption, not an independent binding, and falls under the BLOCKED rule
above. No TWKB derivative is produced for imported tracks.

## Existing corpus note

The geometry-format benchmark found substantial size reduction for the frozen dense track corpus at precision 6, but the stored GeoJSON lacked a declared CRS. That corpus therefore remains blocked from TWKB admission until CRS is independently bound; coordinate plausibility alone is not identity evidence.
