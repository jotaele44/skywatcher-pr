// Development-only handle on the application's MapLibre map.
//
// The runtime receipt spec (frontend/tests/runtime-receipt.spec.mjs) compares
// what the shared map draws with what the backend returned: it reads a source's
// data with map.getSource(id).getData() and asks which features are rendered
// with map.queryRenderedFeatures(). The app keeps the map inside the shared map
// store and exposes no instance, so the store hands it to exposeMap() when it
// creates it. Under the Vite dev server (import.meta.env.DEV) the map is kept on
// globalThis.__skywatcherMaps[name]; a production build replaces the condition
// with false and drops the assignment, so shipped bundles expose nothing.

/**
 * @param {string} name - key under globalThis.__skywatcherMaps
 * @param {unknown} map - the maplibregl.Map instance
 */
export function exposeMap(name, map) {
  if (import.meta.env.DEV) {
    const registry = (globalThis["__skywatcherMaps"] ??= {});
    registry[name] = map;
  }
}
