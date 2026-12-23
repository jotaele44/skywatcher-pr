// MapLibre GL 6 finds its web worker relative to its own module URL. Vite
// rewrites that URL (dep pre-bundling in dev, the bundle in a build), so the app
// asked for a maplibre-gl-worker.mjs that was never served: the worker never
// started and the shared map's style never finished loading. Vite bundles the
// worker and returns its URL; every map imports MapLibre through this module so
// the worker URL is set before the first map is created. Same fix as TheHub's
// server/frontend/src/gis/maplibre.js.
import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";

maplibregl.setWorkerUrl(workerUrl);

export { maplibregl, workerUrl };
