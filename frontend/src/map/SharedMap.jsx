import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import { SharedMapStore } from "./sharedMapStore.js";
import { defaultBasemapFor, PR_CENTER, PR_ZOOM } from "./views.js";

const SharedMapContext = createContext(/** @type {SharedMapStore | null} */ (null));

// Pages can also render without the application frame (unit tests): they
// then talk to this store, which has no map engine and never creates a map.
const detachedStore = new SharedMapStore();

// `maplibregl` is passed in by the application frame so that this module, and
// every page that uses its hooks, can load without a map engine.
export function SharedMapProvider({ children, maplibregl, store: injected }) {
  const ref = useRef(injected || null);
  if (!ref.current) ref.current = new SharedMapStore({ maplibregl });
  const store = ref.current;
  useEffect(() => () => { if (!injected) store.destroy(); }, [store, injected]);
  return <SharedMapContext.Provider value={store}>{children}</SharedMapContext.Provider>;
}

export function useSharedMapStore() {
  return useContext(SharedMapContext) || detachedStore;
}

export function useSharedMap() {
  const store = useSharedMapStore();
  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
  return { store, ...snapshot };
}

/**
 * Activate a map view for as long as the calling page is mounted.
 * Returns the map and whether this view's basemap has finished loading;
 * `epoch` changes every time a style loads, so controllers know to reinstall.
 */
export function useMapView(viewId, basemap) {
  const { store, map, view, ready, epoch, error } = useSharedMap();
  const styleKey = basemap?.styleKey;
  const basemapRef = useRef(basemap);
  basemapRef.current = basemap;
  useEffect(() => {
    const chosen = basemapRef.current || defaultBasemapFor(viewId);
    store.activate(viewId, { camera: { center: PR_CENTER, zoom: PR_ZOOM }, ...chosen });
    return () => store.deactivate(viewId);
    // The style key is read once on entry: later changes are made by the
    // view's own controller, which reports them through store.noteStyle().
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [store, viewId]);
  const active = view === viewId;
  return useMemo(
    () => ({ store, map: active ? map : null, ready: active && ready && Boolean(map), epoch, error: active ? error : null, styleKey }),
    [store, map, active, ready, epoch, error, styleKey],
  );
}

/**
 * Activate an evidence view and hand it the rows it wants drawn. The rows are
 * the page's filtered rows, so the page's filters filter the map.
 */
export function useEvidenceView(viewId, { observations, airports, assets, routes, diagnostic = true }) {
  const view = useMapView(viewId);
  const { store } = view;
  useEffect(() => {
    store.setEvidence({ observations, airports, assets, routes, diagnostic });
  }, [store, observations, airports, assets, routes, diagnostic]);
  return view;
}

// React 18 passes unknown string attributes through; `inert=""` is the DOM form.
export function inertProps(inert) {
  return inert ? { inert: "" } : {};
}

// The fixed, full-window element the map renders into. It sits under all
// chrome; nothing in the application ever changes its size. Its overlay layer
// covers the same box above the canvas and MapLibre's controls, outside
// MapLibre's own container, for panels that float on the map (pin panel).
export function SharedMapHost({ visible }) {
  const store = useSharedMapStore();
  const { insets } = useSharedMap();
  const setContainer = useCallback((node) => store.setContainer(node), [store]);
  const setOverlay = useCallback((node) => store.setOverlay(node), [store]);
  return (
    <div
      className="shared-map-host"
      data-visible={visible ? "true" : "false"}
      {...inertProps(!visible)}
      style={/** @type {React.CSSProperties} */ ({
        "--map-inset-top": `${insets.top}px`,
        "--map-inset-right": `${insets.right}px`,
        "--map-inset-bottom": `${insets.bottom}px`,
        "--map-inset-left": `${insets.left}px`,
      })}
    >
      <div
        ref={setContainer}
        className="h-full w-full"
        role="region"
        aria-label="Puerto Rico airspace map"
      />
      <div ref={setOverlay} className="shared-map-overlay" data-slot="map-overlay" />
    </div>
  );
}
