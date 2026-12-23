// Evidence layers of the shared map: observations, airports, infrastructure
// assets, route segments, restricted zones, flight corridors, the observation
// heatmap, terrain, the municipio density choropleth and imported track files
// (CSV/KML/KMZ/GPX uploaded in Flight Archive → Track files).
//
// These used to be created by each page's own map. They are now installed on
// the one shared map while an evidence view is showing and removed again when
// the map is handed to the live or console view.

// AWS's free public elevation tile set: no API key, same free-public-tile
// precedent as the OSM raster basemap.
const TERRAIN_DEM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png";

export const MARKER_STYLES = Object.freeze({
  observation: "hsl(190 100% 55%)",
  airport: "hsl(38 100% 56%)",
  asset: "hsl(262 52% 66%)",
  importedTrack: "hsl(152 76% 52%)",
});

// Imported tracks are drawn solid only when every point carries a source time;
// a partly timed or untimed path is dashed, so a path with no time evidence
// never looks like a timed track.
export const IMPORTED_TRACK_LAYERS = Object.freeze(["imported-tracks-line", "imported-tracks-untimed"]);

export const EMPTY = /** @type {import("geojson").FeatureCollection} */ (Object.freeze({
  type: "FeatureCollection",
  features: [],
}));

// Catalog layer id -> GL source id for the layers this map draws natively.
const GIS_LAYER_SOURCES = {
  observations: "observations",
  airports: "airports",
  restricted_zones: "zones",
  corridors: "corridors",
  municipios: "municipios",
  imported_tracks: "imported-tracks",
};
export const gisSourceIdFor = (layerId) => GIS_LAYER_SOURCES[layerId];

export const EVIDENCE_SOURCES = Object.freeze([
  "routes", "zones", "corridors", "obs-heatmap", "assets", "airports", "observations", "terrain-dem", "municipios",
  "imported-tracks",
]);
export const EVIDENCE_LAYERS = Object.freeze([
  "hillshade", "municipios-fill", "municipios-line", "routes-line", "zones-fill", "zones-line",
  "corridors-fill", "corridors-line", "obs-heatmap-layer", ...IMPORTED_TRACK_LAYERS,
  "assets-dot", "airports-dot", "observations-dot",
]);
export const CLICKABLE_LAYERS = Object.freeze([
  "observations-dot", "airports-dot", "assets-dot", "zones-fill", "corridors-fill", ...IMPORTED_TRACK_LAYERS,
]);

// Each feature's id is its row's index, so pins drawn at the same position stay
// apart when the map is asked what lies under the pointer (the pin panel lists
// every one of them).
export function toPointCollection(rows, latKey = "latitude", lonKey = "longitude") {
  return /** @type {import("geojson").FeatureCollection<import("geojson").Point>} */ ({
    type: "FeatureCollection",
    features: rows.flatMap((r, i) => (
      r[latKey] != null && r[lonKey] != null
        ? [{
          type: "Feature",
          id: i,
          geometry: { type: "Point", coordinates: [Number(r[lonKey]), Number(r[latKey])] },
          properties: r,
        }]
        : []
    )),
  });
}

export function toLineCollection(rows) {
  return /** @type {import("geojson").FeatureCollection<import("geojson").LineString>} */ ({
    type: "FeatureCollection",
    features: rows
      .filter((r) => r.start_lat != null && r.start_lon != null && r.end_lat != null && r.end_lon != null)
      .map((r) => ({
        type: "Feature",
        geometry: {
          type: "LineString",
          coordinates: [
            [Number(r.start_lon), Number(r.start_lat)],
            [Number(r.end_lon), Number(r.end_lat)],
          ],
        },
        properties: r,
      })),
  });
}

const visibility = (on) => (on ? "visible" : "none");

/**
 * Add every evidence source and layer to `map`. Idempotent.
 * @param {any} map
 * @param {object} state
 * @param {{observations: any[], airports: any[], assets: any[], routes: any[]}} state.rows
 * @param {{zones?: any, corridors?: any, heatmap?: any}} [state.geo] - fetched polygons, when already known.
 * @param {{zones: boolean, corridors: boolean, heatmap: boolean, municipios: boolean, importedTracks?: boolean}} state.show
 */
export function installEvidenceLayers(map, { rows, geo = {}, show }) {
  const source = (id, spec) => { if (!map.getSource(id)) map.addSource(id, spec); };
  const layer = (spec) => { if (!map.getLayer(spec.id)) map.addLayer(spec); };

  source("terrain-dem", { type: "raster-dem", tiles: [TERRAIN_DEM_URL], tileSize: 256, encoding: "terrarium" });
  layer({
    id: "hillshade", type: "hillshade", source: "terrain-dem",
    paint: { "hillshade-exaggeration": 0.6 },
    layout: { visibility: "none" },
  });

  source("municipios", { type: "geojson", data: EMPTY });
  layer({
    id: "municipios-fill", type: "fill", source: "municipios",
    paint: {
      "fill-color": [
        "interpolate", ["linear"], ["coalesce", ["get", "observation_density_norm"], 0],
        0, "rgba(94, 234, 212, 0.05)",
        1, "rgba(94, 234, 212, 0.75)",
      ],
      "fill-opacity": 1,
    },
    layout: { visibility: visibility(show.municipios) },
  });
  layer({
    id: "municipios-line", type: "line", source: "municipios",
    paint: { "line-color": "rgba(94, 234, 212, 0.5)", "line-width": 1 },
    layout: { visibility: visibility(show.municipios) },
  });

  source("routes", { type: "geojson", data: toLineCollection(rows.routes) });
  layer({
    id: "routes-line", type: "line", source: "routes",
    paint: { "line-color": "hsl(190 100% 60%)", "line-width": 1.6, "line-dasharray": [3, 2], "line-opacity": 0.7 },
  });

  // Backend ids become feature ids, so overlapping polygons stay apart under the pointer.
  source("zones", { type: "geojson", data: geo.zones || EMPTY, promoteId: "feature_id" });
  layer({
    id: "zones-fill", type: "fill", source: "zones",
    paint: { "fill-color": "hsl(0 84% 60%)", "fill-opacity": 0.08 },
    layout: { visibility: visibility(show.zones) },
  });
  layer({
    id: "zones-line", type: "line", source: "zones",
    paint: { "line-color": "hsl(0 84% 60% / 0.6)", "line-width": 1 },
    layout: { visibility: visibility(show.zones) },
  });

  source("corridors", { type: "geojson", data: geo.corridors || EMPTY, promoteId: "corridor_id" });
  layer({
    id: "corridors-fill", type: "fill", source: "corridors",
    paint: { "fill-color": "hsl(38 100% 56%)", "fill-opacity": 0.1 },
    layout: { visibility: visibility(show.corridors) },
  });
  layer({
    id: "corridors-line", type: "line", source: "corridors",
    paint: { "line-color": "hsl(38 100% 56% / 0.6)", "line-width": 1, "line-dasharray": [2, 2] },
    layout: { visibility: visibility(show.corridors) },
  });

  source("obs-heatmap", { type: "geojson", data: geo.heatmap || EMPTY });
  layer({
    id: "obs-heatmap-layer", type: "heatmap", source: "obs-heatmap",
    paint: {
      "heatmap-weight": ["get", "intensity"],
      "heatmap-intensity": 1.1,
      "heatmap-radius": 22,
      "heatmap-opacity": 0.75,
    },
    layout: { visibility: visibility(show.heatmap) },
  });

  // Fetched from the GIS layer only while shown; track ids become feature ids.
  source("imported-tracks", { type: "geojson", data: geo.importedTracks || EMPTY, promoteId: "track_id" });
  layer({
    id: "imported-tracks-line", type: "line", source: "imported-tracks",
    filter: ["==", ["get", "time_basis"], "timestamped"],
    paint: { "line-color": MARKER_STYLES.importedTrack, "line-width": 2.2, "line-opacity": 0.9 },
    layout: { visibility: visibility(show.importedTracks), "line-join": "round", "line-cap": "round" },
  });
  layer({
    id: "imported-tracks-untimed", type: "line", source: "imported-tracks",
    filter: ["!=", ["get", "time_basis"], "timestamped"],
    paint: { "line-color": MARKER_STYLES.importedTrack, "line-width": 2, "line-opacity": 0.8, "line-dasharray": [2, 2] },
    layout: { visibility: visibility(show.importedTracks), "line-join": "round" },
  });

  source("assets", { type: "geojson", data: toPointCollection(rows.assets) });
  layer({
    id: "assets-dot", type: "circle", source: "assets",
    paint: { "circle-radius": 4.5, "circle-color": MARKER_STYLES.asset, "circle-opacity": 0.85, "circle-stroke-color": "#0b1220", "circle-stroke-width": 1 },
  });

  source("airports", { type: "geojson", data: toPointCollection(rows.airports) });
  layer({
    id: "airports-dot", type: "circle", source: "airports",
    paint: { "circle-radius": 5, "circle-color": MARKER_STYLES.airport, "circle-opacity": 0.9, "circle-stroke-color": "#0b1220", "circle-stroke-width": 1 },
  });

  source("observations", { type: "geojson", data: toPointCollection(rows.observations) });
  layer({
    id: "observations-dot", type: "circle", source: "observations",
    paint: { "circle-radius": 3.5, "circle-color": MARKER_STYLES.observation, "circle-opacity": 0.9, "circle-stroke-color": "#0b1220", "circle-stroke-width": 0.5 },
  });
}

// Take the evidence layers off a map that stays alive. Safe to call after the
// style was replaced: nothing of ours is in the new style then.
export function removeEvidenceLayers(map) {
  try {
    map.setTerrain?.(null);
    for (const id of [...EVIDENCE_LAYERS].reverse()) if (map.getLayer(id)) map.removeLayer(id);
    for (const id of EVIDENCE_SOURCES) if (map.getSource(id)) map.removeSource(id);
  } catch {
    // Style already gone.
  }
}

export function setLayersVisible(map, ids, on) {
  for (const id of ids) if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", visibility(on));
}

// [[west, south], [east, north]] of a LineString feature, or null when it has
// no usable coordinates.
export function lineBounds(feature) {
  const coordinates = feature?.geometry?.type === "LineString" ? feature.geometry.coordinates : [];
  let west = Infinity; let south = Infinity; let east = -Infinity; let north = -Infinity;
  for (const point of coordinates) {
    const [lon, lat] = point || [];
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) continue;
    west = Math.min(west, lon); east = Math.max(east, lon);
    south = Math.min(south, lat); north = Math.max(north, lat);
  }
  return Number.isFinite(west) ? [[west, south], [east, north]] : null;
}

// The `?imported_track=<track_id>` a "Open on map" link carries, or null.
export function importedTrackParam(search) {
  const raw = new URLSearchParams(search || "").get("imported_track");
  return raw && /^[1-9][0-9]{0,17}$/.test(raw) ? Number(raw) : null;
}
