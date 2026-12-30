// The map views of the application, declared in one place.
//
// Every entry is a route that shows the shared full-window map (spatial-first
// profile, hub GUI standard §4.1). Every other route is a data-first page.
// A view names the basemap family it needs; the shared map only replaces its
// style when the family's key changes, so the evidence views share one style.
import { getBasemap, LOCAL_BLANK_STYLE_ID } from "../console/basemapRegistry.js";

export const PR_CENTER = [-66.35, 18.2];
export const PR_ZOOM = 8.2;

export const OSM_STYLE_ID = "osm-raster";

// Public OpenStreetMap raster tiles: no key, attributed on the map.
export const OSM_STYLE = Object.freeze({
  version: 8,
  sources: {
    osm: {
      type: "raster",
      tiles: ["https://a.tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      attribution: "© OpenStreetMap contributors",
    },
  },
  layers: [
    { id: "bg", type: "background", paint: { "background-color": "hsl(220 34% 4%)" } },
    { id: "osm", type: "raster", source: "osm", paint: { "raster-opacity": 0.55, "raster-saturation": -0.4 } },
  ],
});

const osmBasemap = () => ({ styleKey: OSM_STYLE_ID, style: structuredClone(OSM_STYLE), offline: false });

export const MAP_VIEWS = Object.freeze([
  { id: "live", route: "/live", label: "Live Airspace", controller: "live", network: true },
  { id: "console", route: "/console", label: "Interactive Console", controller: "console", network: false },
  { id: "ocean", route: "/ocean", label: "OceanWatcher", controller: "ocean", network: true },
  { id: "observations", route: "/observations", label: "Airspace Observations", controller: "evidence", network: true },
  { id: "routes", route: "/routes", label: "Route-Line Mining", controller: "evidence", network: true },
  { id: "airports", route: "/airports", label: "PR Airports", controller: "evidence", network: true },
  { id: "spatial-truth", route: "/spatial-truth", label: "Aircraft Spatial Truth", controller: "evidence", network: true },
]);

const BY_ROUTE = new Map(MAP_VIEWS.map((view) => [view.route, view]));
const BY_ID = new Map(MAP_VIEWS.map((view) => [view.id, view]));

export function mapViewForPath(pathname) {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
  return BY_ROUTE.get(path) || null;
}

export function getMapView(id) {
  const view = BY_ID.get(id);
  if (!view) throw new Error(`Unknown map view: ${id}`);
  return view;
}

export function isEvidenceView(id) {
  return BY_ID.get(id)?.controller === "evidence";
}

// Basemap a view starts on. The live view passes its own (the operator picks
// it in the layer menu); the console is offline by rule.
export function defaultBasemapFor(id) {
  const view = getMapView(id);
  if (view.controller === "console") {
    const basemap = getBasemap(LOCAL_BLANK_STYLE_ID);
    return { styleKey: basemap.id, style: basemap.style, offline: true };
  }
  return osmBasemap();
}
