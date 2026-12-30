// MapLibre runtime for the /live airspace map. Owns every source and layer;
// React components only call the methods below. All ids start with "sw-" so
// they survive basemap switches (vector basemaps replace the whole style).
//
// The engine normally runs on the application's shared map (ADR-0004): pass
// `map` and it adds its layers, controls and handlers to that instance and
// removes exactly those on destroy(). Without `map` it creates its own.
import { plainStyleOnFailure } from "@/map/styleFallback";
import {
  BASE_LAYERS, GLYPHS_URL, LABEL_FONT, OVERLAYS, customBaseLayer, findBaseLayer, findOverlay, resolveTiles,
} from "./sourceCatalog.js";
import { createAircraftImages } from "./aircraftIcons.js";
import { Aircraft3DLayer } from "./aircraft3d.js";
import { TERRAIN_ATTRIBUTION, TERRAIN_DEM_URL } from "./elevation.js";

const EMPTY = Object.freeze({ type: "FeatureCollection", features: [] });
const WORLD = { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]]] } }] };
const TOP_LAYER = "sw-rings-line";
const AIRCRAFT_LAYERS = ["sw-aircraft", "sw-aircraft-dots"];
const AIRCRAFT_ATTRIBUTION = 'Aircraft: <a href="https://adsb.fi">adsb.fi</a>, <a href="https://opensky-network.org">OpenSky</a>, <a href="https://adsb.lol">adsb.lol</a> (ODbL 1.0)';
export const STYLE_ERROR = "style";
const LAYER_3D = "sw-aircraft-3d";
const TERRAIN_SOURCE = "sw-terrain";
export const MAX_PITCH = 75;
const PITCH_3D = 60;
const SHAPE_SCALE = ["match", ["get", "shape"], "heavy", 1.15, "prop", 0.8, "helicopter", 0.9, "glider", 0.9, "ground", 0.6, "balloon", 0.8, 1];

function rasterSource(entry, apiBase, now = new Date()) {
  const source = {
    type: "raster",
    tiles: resolveTiles(entry, { now, apiBase }),
    tileSize: entry.tileSize || 256,
    minzoom: entry.minzoom ?? 0,
    maxzoom: Math.ceil(entry.maxzoom ?? 19),
    attribution: entry.attribution,
  };
  if (entry.bounds) source.bounds = entry.bounds;
  return source;
}

export function rasterBaseStyle(entry, apiBase) {
  return {
    version: 8,
    glyphs: GLYPHS_URL,
    sources: { "sw-base": rasterSource(entry, apiBase) },
    layers: [
      { id: "sw-base-background", type: "background", paint: { "background-color": "#0b1622" } },
      { id: "sw-base", type: "raster", source: "sw-base" },
    ],
  };
}

function resolveBaseLayer(id, customTemplate) {
  if (id === "custom_tiles" && customTemplate) return customBaseLayer(customTemplate);
  return findBaseLayer(id) || BASE_LAYERS[1];
}

// Style (object or URL) and identity of a live basemap, for callers that set
// the style before the engine exists (the shared map store).
export function liveBasemap(baseLayerId, customTemplate = "", apiBase = "") {
  const base = resolveBaseLayer(baseLayerId, customTemplate);
  return {
    styleKey: `live:${baseLayerId}:${baseLayerId === "custom_tiles" ? customTemplate : ""}`,
    style: base.kind === "vector-style" ? base.styleUrl : rasterBaseStyle(base, apiBase),
    offline: false,
  };
}

export class LiveMapEngine {
  /**
   * @param {object} options
   * @param {any} options.maplibregl - the MapLibre GL JS module.
   * @param {any} [options.map] - an existing map to run on; the engine then never removes it.
   * @param {HTMLElement} [options.container] - required when no map is passed.
   * @param {{center?: number[], zoom?: number, bearing?: number, pitch?: number}} [options.viewport] - on a shared map only bearing and pitch are used, unless it has a center.
   * @param {string} options.baseLayerId
   * @param {string} [options.customTemplate]
   * @param {string} [options.apiBase]
   * @param {(hex: string, options: {additive: boolean}) => void} [options.onSelect]
   * @param {(view: {center: number[], zoom: number, bearing: number, pitch: number, bounds: number[]}) => void} [options.onViewChange]
   * @param {(camera: {bearing: number, pitch: number}) => void} [options.onCamera] - while the map turns or tilts.
   * @param {(lonLat: number[] | null) => void} [options.onPointer] - where the mouse points, null when it leaves.
   * @param {(height: number) => void} [options.onCreditsHeight] - pixels the credits take at the bottom edge.
   * @param {(sourceId: string, message: string) => void} [options.onSourceError]
   * @param {(engine: LiveMapEngine) => void} [options.onReady]
   */
  constructor({ maplibregl, map = null, container = null, viewport = null, baseLayerId, customTemplate, apiBase = "", onSelect, onViewChange, onCamera, onPointer, onCreditsHeight, onSourceError, onReady }) {
    if (!map && !maplibregl?.Map) throw new Error("MapLibre GL JS is unavailable.");
    this.maplibregl = maplibregl;
    this.apiBase = apiBase;
    this.onSelect = onSelect || (() => {});
    this.onViewChange = onViewChange || (() => {});
    this.onCamera = onCamera || (() => {});
    this.onPointer = onPointer || (() => {});
    this.onSourceError = onSourceError || (() => {});
    this.overlays = new Set();
    this.timers = new Map();
    this.data = { aircraft: EMPTY, trails: EMPTY, trackLabels: EMPTY, rings: EMPTY, you: EMPTY, area: EMPTY };
    this.scene3d = { aircraft: [], trails: [], exaggeration: 3 };
    this.layer3d = null;
    this.mode3d = false;
    this.pickPoint = null;
    this.visibility = { aircraftWebGL: true, aircraftPositions: true, aircraftTrails: true, yourPosition: true, rangeRings: true };
    this.dim = { enabled: true, amount: 0.45 };
    this.destroyed = false;
    this.customTemplate = customTemplate || "";
    this.baseLayerId = baseLayerId;
    this.images = null;

    this.ownsMap = !map;
    this.handlers = [];
    this.insetOffset = null;
    if (map) {
      this.map = map;
      // Other views get their own camera angle and limits back in destroy().
      this.restore = { maxPitch: map.getMaxPitch?.() ?? 60, bearing: map.getBearing?.() ?? 0, pitch: map.getPitch?.() ?? 0 };
      const { center, zoom, bearing = 0, pitch = 0 } = viewport || {};
      map.jumpTo?.({ ...(center ? { center, zoom } : {}), bearing, pitch: Math.min(MAX_PITCH, pitch) });
      map.setMaxPitch?.(MAX_PITCH);
    } else {
      const base = this.resolveBase(baseLayerId);
      this.map = new maplibregl.Map({
        container,
        style: base.kind === "vector-style" ? base.styleUrl : rasterBaseStyle(base, apiBase),
        center: viewport.center,
        zoom: viewport.zoom,
        bearing: viewport.bearing || 0,
        pitch: viewport.pitch || 0,
        attributionControl: false,
        maxPitch: MAX_PITCH,
      });
    }
    this.attribution = new maplibregl.AttributionControl({
      // On the control, not on a source: MapLibre drops a source's credit while
      // its layers are hidden, as they are in 3D, and the feeds require theirs.
      compact: false, customAttribution: AIRCRAFT_ATTRIBUTION,
    });
    this.map.addControl(this.attribution, "bottom-right");
    this.map.getContainer?.().classList.add("live-map");
    this.watchCredits(onCreditsHeight);
    this.scale = new maplibregl.ScaleControl({ unit: "nautical", maxWidth: 110 });
    this.map.addControl(this.scale, "bottom-left");

    this.bind("styleimagemissing", (event) => this.addMissingImage(event.id));
    this.bind("style.load", () => this.installLayers());
    this.bind("load", () => onReady?.(this));
    this.bind("moveend", () => this.onViewChange(this.view()));
    for (const name of ["rotate", "pitch"]) this.bind(name, () => this.onCamera({ bearing: this.map.getBearing(), pitch: this.map.getPitch() }));
    this.bind("click", (event) => this.handleClick(event));
    this.bind("mousemove", (event) => {
      this.onPointer([event.lngLat.lng, event.lngLat.lat]);
      if (this.layer3d && !this.pickPoint) this.map.getCanvas().style.cursor = this.layer3d.pick(event.point) ? "pointer" : "";
    });
    this.bind("mouseout", () => this.onPointer(null));
    // Heights come with the elevation tiles, which arrive after the aircraft.
    this.bind("idle", () => this.settleGround());
    for (const layer of AIRCRAFT_LAYERS) {
      this.bind("mouseenter", () => this.setCursor("pointer"), layer);
      this.bind("mouseleave", () => this.setCursor(""), layer);
    }
    this.bind("error", (event) => {
      const sourceId = event?.sourceId || event?.source?.id || null;
      this.onSourceError(sourceId, event?.error?.message || "map error");
    });
    // A shared map is handed over after its "style.load" (SharedMapStore.ready),
    // so install now. isStyleLoaded() is no test for that: it stays false while
    // tiles download, and the event it would leave us waiting for has fired.
    if (map) this.installLayers();
  }

  bind(eventName, handler, layer) {
    if (layer) this.map.on(eventName, layer, handler);
    else this.map.on(eventName, handler);
    this.handlers.push([eventName, handler, layer]);
  }

  // The credits must stay readable, so the scale and the page's own controls
  // stay above however many lines they take.
  watchCredits(onHeight) {
    const credits = this.map.getContainer?.().querySelector(".maplibregl-ctrl-attrib");
    if (!credits || typeof ResizeObserver === "undefined") return;
    this.creditsObserver = new ResizeObserver(() => {
      const height = Math.ceil(credits.getBoundingClientRect().height);
      this.map.getContainer().style.setProperty("--live-credits", `${height}px`);
      onHeight?.(height);
    });
    this.creditsObserver.observe(credits);
  }

  setCursor(cursor) {
    this.map.getCanvas().style.cursor = this.pickPoint ? "crosshair" : cursor;
  }

  baseStyle(id = this.baseLayerId) {
    const base = this.resolveBase(id);
    return base.kind === "vector-style" ? base.styleUrl : rasterBaseStyle(base, this.apiBase);
  }

  resolveBase(id) {
    return resolveBaseLayer(id, this.customTemplate);
  }

  view() {
    const bounds = this.map.getBounds();
    const center = this.map.getCenter();
    return {
      center: [center.lng, center.lat],
      zoom: this.map.getZoom(),
      bearing: this.map.getBearing?.() ?? 0,
      pitch: this.map.getPitch?.() ?? 0,
      bounds: [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()],
    };
  }

  // ── base layers ────────────────────────────────────────────────────────────
  setBaseLayer(id, customTemplate = this.customTemplate) {
    if (this.destroyed) return;
    this.customTemplate = customTemplate;
    this.baseLayerId = id;
    const next = this.baseStyle(id);
    this.stopFallback?.();
    this.remove3d(); // a style change drops custom layers; "style.load" adds it again
    // Attached first: MapLibre reports a failed style on the map itself.
    this.stopFallback = typeof next === "string"
      ? plainStyleOnFailure(this.map, (message) => this.onSourceError(STYLE_ERROR, message))
      : null;
    this.map.setStyle(next, {
      diff: false,
      transformStyle: (previous, incoming) => {
        const keepSources = Object.fromEntries(
          Object.entries(previous?.sources || {}).filter(([key]) => key.startsWith("sw-") && key !== "sw-base"),
        );
        const keepLayers = (previous?.layers || []).filter((layer) => layer.id.startsWith("sw-") && !layer.id.startsWith("sw-base"));
        return {
          ...incoming,
          glyphs: incoming.glyphs || GLYPHS_URL,
          sources: { ...incoming.sources, ...keepSources },
          layers: [...incoming.layers, ...keepLayers],
        };
      },
    });
  }

  // ── images ─────────────────────────────────────────────────────────────────
  addMissingImage(id) {
    if (!id?.startsWith("sw-ac-")) return;
    if (!this.images) this.images = createAircraftImages();
    for (const { id: imageId, image, options } of this.images) {
      if (!this.map.hasImage(imageId)) this.map.addImage(imageId, image, options);
    }
  }

  // ── our layers ─────────────────────────────────────────────────────────────
  installLayers() {
    if (this.destroyed) return;
    const map = this.map;
    const ensureSource = (id, data) => { if (!map.getSource(id)) map.addSource(id, { type: "geojson", data }); };
    ensureSource("sw-dim", WORLD);
    ensureSource("sw-rings", this.data.rings);
    ensureSource("sw-area", this.data.area);
    ensureSource("sw-trails", this.data.trails);
    ensureSource("sw-track-labels", this.data.trackLabels);
    ensureSource("sw-you", this.data.you);
    ensureSource("sw-aircraft", this.data.aircraft);
    const add = (layer, before) => { if (!map.getLayer(layer.id)) map.addLayer(layer, before && map.getLayer(before) ? before : undefined); };

    add({ id: "sw-dim", type: "fill", source: "sw-dim", paint: { "fill-color": "#000", "fill-opacity": this.dim.enabled ? this.dim.amount : 0 } });
    add({ id: TOP_LAYER, type: "line", source: "sw-rings", filter: ["==", ["get", "kind"], "ring"], paint: { "line-color": "#0b0b0b", "line-width": 1.2, "line-opacity": 0.85 } });
    add({ id: "sw-rings-label", type: "symbol", source: "sw-rings", filter: ["==", ["get", "kind"], "ring-label"], layout: { "text-field": ["get", "label"], "text-font": LABEL_FONT, "text-size": 11, "text-offset": [0, -0.8] }, paint: { "text-color": "#fff", "text-halo-color": "#000", "text-halo-width": 1.2 } });
    add({ id: "sw-area-fill", type: "fill", source: "sw-area", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": "#38bdf8", "fill-opacity": 0.08 } });
    add({ id: "sw-area-line", type: "line", source: "sw-area", paint: { "line-color": "#38bdf8", "line-width": 1.6, "line-dasharray": [3, 2] } });
    add({ id: "sw-area-points", type: "circle", source: "sw-area", filter: ["==", ["geometry-type"], "Point"], paint: { "circle-radius": 4, "circle-color": "#38bdf8", "circle-stroke-color": "#fff", "circle-stroke-width": 1 } });
    add({ id: "sw-trails", type: "line", source: "sw-trails", layout: { "line-cap": "round" }, paint: { "line-color": ["get", "color"], "line-width": 2, "line-opacity": ["case", ["get", "stale"], 0.4, 0.9] } });
    add({ id: "sw-track-labels", type: "symbol", source: "sw-track-labels", layout: { "text-field": ["get", "label"], "text-font": LABEL_FONT, "text-size": 10, "text-anchor": "left", "text-offset": [0.6, 0], "text-allow-overlap": false }, paint: { "text-color": "#fff", "text-halo-color": "#000", "text-halo-width": 1.2 } });
    add({ id: "sw-you", type: "circle", source: "sw-you", paint: { "circle-radius": 6, "circle-color": "#2f81f7", "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
    add({ id: "sw-aircraft-dots", type: "circle", source: "sw-aircraft", paint: { "circle-radius": ["case", ["get", "selected"], 6, 4], "circle-color": ["get", "color"], "circle-stroke-color": ["case", ["get", "selected"], "#fff", "#000"], "circle-stroke-width": 1, "circle-opacity": ["get", "opacity"] } });
    add({
      id: "sw-aircraft",
      type: "symbol",
      source: "sw-aircraft",
      layout: {
        "symbol-sort-key": ["get", "sortKey"],
        "icon-image": ["get", "icon"],
        "icon-size": ["interpolate", ["linear"], ["zoom"], 3, ["*", 0.5, SHAPE_SCALE], 8, ["*", 0.8, SHAPE_SCALE], 12, ["*", 1, SHAPE_SCALE]],
        "icon-rotate": ["get", "track"],
        "icon-rotation-alignment": "map",
        "icon-allow-overlap": true,
        "icon-ignore-placement": true,
        "text-field": ["get", "label"],
        "text-font": LABEL_FONT,
        "text-size": 11,
        "text-anchor": "top",
        "text-offset": [0, 1.2],
        "text-optional": true,
        "text-allow-overlap": false,
      },
      paint: {
        "icon-color": ["get", "color"],
        "icon-halo-color": ["case", ["get", "emergency"], "#ff1f1f", ["get", "selected"], "#ffffff", "#000000"],
        "icon-halo-width": ["case", ["get", "selected"], 2, ["get", "emergency"], 2, 1],
        "icon-opacity": ["get", "opacity"],
        "text-color": "#ffffff",
        "text-halo-color": "#000000",
        "text-halo-width": 1.4,
      },
    });
    for (const id of this.overlays) this.installOverlay(id);
    if (this.mode3d) this.install3d();
    this.applyVisibility();
    this.applyDim();
  }

  // ── 3D ─────────────────────────────────────────────────────────────────────
  // Terrain plus our own layer for everything that has an altitude. Flat mode
  // adds none of it.
  set3d(on, { tilt = true } = {}) {
    if (this.destroyed || this.mode3d === Boolean(on)) return;
    this.mode3d = Boolean(on);
    if (this.mode3d) {
      if (this.map.getLayer("sw-aircraft")) this.install3d();
      if (tilt && this.map.getPitch() < 30) this.map.easeTo({ pitch: PITCH_3D, duration: 700 });
    } else {
      this.remove3d();
      if (tilt && this.map.getPitch() > 0) this.map.easeTo({ pitch: 0, duration: 700 });
    }
    this.applyVisibility();
  }

  install3d() {
    if (!this.map.getSource(TERRAIN_SOURCE)) {
      this.map.addSource(TERRAIN_SOURCE, { type: "raster-dem", tiles: [TERRAIN_DEM_URL], tileSize: 256, maxzoom: 14, encoding: "terrarium", attribution: TERRAIN_ATTRIBUTION });
    }
    this.map.setTerrain({ source: TERRAIN_SOURCE, exaggeration: this.scene3d.exaggeration });
    if (this.layer3d) return;
    this.layer3d = new Aircraft3DLayer(LAYER_3D);
    this.layer3d.setScene(this.scene3d);
    try {
      this.map.addLayer(this.layer3d);
    } catch (error) {
      this.onSourceError(LAYER_3D, error.message); // the page says so; the map goes on
    }
  }

  remove3d() {
    if (!this.layer3d) return;
    this.layer3d = null;
    if (this.map.getLayer(LAYER_3D)) this.map.removeLayer(LAYER_3D);
    this.map.setTerrain(null);
    if (this.map.getSource(TERRAIN_SOURCE)) this.map.removeSource(TERRAIN_SOURCE);
  }

  /** @param {{aircraft?: any[], trails?: any[], points?: any[], exaggeration?: number}} scene */
  setScene3d(scene) {
    const scaled = scene.exaggeration !== undefined && scene.exaggeration !== this.scene3d.exaggeration;
    this.scene3d = { ...this.scene3d, ...scene };
    if (!this.layer3d) return;
    if (scaled) this.map.setTerrain({ source: TERRAIN_SOURCE, exaggeration: this.scene3d.exaggeration });
    this.layer3d.setScene(this.scene3d);
  }

  settleGround() {
    if (this.layer3d?.groundMoved()) this.map.triggerRepaint();
  }

  // ── drawn area ─────────────────────────────────────────────────────────────
  setArea(points, closed) {
    const ring = closed && points.length >= 3 ? [...points, points[0]] : null;
    const line = points.length >= 2 ? [{ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: points } }] : [];
    this.setData("area", "sw-area", {
      type: "FeatureCollection",
      features: ring
        ? [{ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring] } }]
        : [...line, ...points.map((p) => ({ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: p } }))],
    });
  }

  /** While set, map clicks give a position instead of selecting an aircraft. */
  setPickPoint(handler) {
    this.pickPoint = handler || null;
    if (!this.destroyed) this.setCursor("");
  }

  setData(key, sourceId, data) {
    this.data[key] = data;
    if (this.destroyed) return;
    const source = this.map.getSource(sourceId);
    if (source?.setData) source.setData(data);
  }

  setAircraft(collection) { this.setData("aircraft", "sw-aircraft", collection); }
  setTrails(collection) { this.setData("trails", "sw-trails", collection); }
  setTrackLabels(collection) { this.setData("trackLabels", "sw-track-labels", collection); }
  setRangeRings(collection) { this.setData("rings", "sw-rings", collection); }
  setYourPosition(lonLat) {
    this.setData("you", "sw-you", lonLat ? { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: lonLat } }] } : EMPTY);
  }

  setFeatureVisibility(visibility) {
    this.visibility = { ...this.visibility, ...visibility };
    this.applyVisibility();
  }

  applyVisibility() {
    if (this.destroyed || !this.map.getLayer("sw-aircraft")) return;
    const v = this.visibility;
    const show = (id, on) => this.map.getLayer(id) && this.map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
    const flat = !this.mode3d;
    show("sw-aircraft", flat && v.aircraftPositions && v.aircraftWebGL);
    show("sw-aircraft-dots", flat && v.aircraftPositions && !v.aircraftWebGL);
    show("sw-trails", flat && v.aircraftTrails);
    show("sw-track-labels", flat && v.aircraftTrails);
    this.layer3d?.setScene({ showAircraft: v.aircraftPositions, showTrails: v.aircraftTrails });
    show("sw-you", v.yourPosition);
    show(TOP_LAYER, v.rangeRings);
    show("sw-rings-label", v.rangeRings);
  }

  setDim(enabled, amount) {
    this.dim = { enabled: Boolean(enabled), amount: Math.min(0.9, Math.max(0, Number(amount) || 0)) };
    this.applyDim();
  }

  applyDim() {
    if (this.destroyed || !this.map.getLayer("sw-dim")) return;
    this.map.setPaintProperty("sw-dim", "fill-opacity", this.dim.enabled ? this.dim.amount : 0);
  }

  setScaleUnit(unit) {
    this.scale?.setUnit?.(unit);
  }

  // ── overlays ───────────────────────────────────────────────────────────────
  setOverlay(id, visible) {
    if (this.destroyed) return;
    if (visible) {
      this.overlays.add(id);
      if (this.map.getLayer(TOP_LAYER)) this.installOverlay(id);
    } else {
      this.overlays.delete(id);
      this.removeOverlay(id);
    }
  }

  overlayLayerIds(id) {
    return [`sw-ov-${id}`, `sw-ov-${id}-fill`, `sw-ov-${id}-line`, `sw-ov-${id}-label`];
  }

  removeOverlay(id) {
    clearInterval(this.timers.get(id));
    this.timers.delete(id);
    for (const layerId of this.overlayLayerIds(id)) if (this.map.getLayer(layerId)) this.map.removeLayer(layerId);
    if (this.map.getSource(`sw-ov-${id}`)) this.map.removeSource(`sw-ov-${id}`);
  }

  installOverlay(id) {
    const entry = findOverlay(id);
    if (!entry || this.map.getSource(`sw-ov-${id}`)) return;
    const sourceId = `sw-ov-${id}`;
    const opacity = entry.opacity ?? 1;
    if (entry.kind === "raster") {
      this.map.addSource(sourceId, rasterSource(entry, this.apiBase));
      this.map.addLayer({ id: sourceId, type: "raster", source: sourceId, paint: { "raster-opacity": opacity } }, TOP_LAYER);
      if (entry.refreshMs) {
        this.timers.set(id, setInterval(() => {
          this.map.getSource(sourceId)?.setTiles?.(resolveTiles(entry, { now: new Date(), apiBase: this.apiBase }));
        }, entry.refreshMs));
      }
    } else if (entry.kind === "geojson") {
      this.map.addSource(sourceId, { type: "geojson", data: entry.url, attribution: entry.attribution });
      const polygons = ["match", ["geometry-type"], ["Polygon", "MultiPolygon"], true, false];
      this.map.addLayer({ id: `${sourceId}-fill`, type: "fill", source: sourceId, filter: polygons, paint: { "fill-color": entry.fill, "fill-opacity": opacity } }, TOP_LAYER);
      this.map.addLayer({ id: `${sourceId}-line`, type: "line", source: sourceId, paint: { "line-color": entry.stroke, "line-width": entry.lineWidth || 1, "line-opacity": opacity } }, TOP_LAYER);
      if (entry.showLabel) {
        this.map.addLayer({
          id: `${sourceId}-label`, type: "symbol", source: sourceId,
          layout: { "text-field": entry.labelExpression || ["coalesce", ["get", entry.labelField || "name"], ""], "text-font": LABEL_FONT, "text-size": 12 },
          paint: { "text-color": "#000", "text-halo-color": "#fff", "text-halo-width": 2 },
        }, TOP_LAYER);
      }
      if (entry.refreshMs) {
        this.timers.set(id, setInterval(() => this.map.getSource(sourceId)?.setData?.(entry.url), entry.refreshMs));
      }
    } else if (entry.kind === "rainviewer") {
      this.installRainViewer(entry, sourceId, opacity);
    }
  }

  async rainViewerTiles(entry) {
    const response = await fetch(entry.indexUrl, { credentials: "omit" });
    if (!response.ok) throw new Error(`RainViewer index HTTP ${response.status}`);
    const maps = await response.json();
    const past = maps?.radar?.past || [];
    if (!past.length) throw new Error("RainViewer index lists no radar frames");
    return [`${maps.host}${past[past.length - 1].path}/512/{z}/{x}/{y}/6/1_1.png`];
  }

  async installRainViewer(entry, sourceId, opacity) {
    try {
      const tiles = await this.rainViewerTiles(entry);
      if (this.destroyed || !this.overlays.has(entry.id) || this.map.getSource(sourceId)) return;
      this.map.addSource(sourceId, { type: "raster", tiles, tileSize: entry.tileSize, maxzoom: entry.maxzoom, attribution: entry.attribution });
      this.map.addLayer({ id: sourceId, type: "raster", source: sourceId, paint: { "raster-opacity": opacity } }, TOP_LAYER);
      this.timers.set(entry.id, setInterval(async () => {
        try {
          this.map.getSource(sourceId)?.setTiles?.(await this.rainViewerTiles(entry));
        } catch (error) {
          this.onSourceError(sourceId, error.message);
        }
      }, entry.refreshMs));
    } catch (error) {
      this.onSourceError(sourceId, error.message);
    }
  }

  // ── interaction ────────────────────────────────────────────────────────────
  handleClick(event) {
    if (this.pickPoint) {
      this.pickPoint([event.lngLat.lng, event.lngLat.lat]);
      return;
    }
    const additive = Boolean(event.originalEvent?.ctrlKey || event.originalEvent?.metaKey);
    if (this.layer3d) {
      this.onSelect(this.layer3d.pick(event.point), { additive });
      return;
    }
    const pad = 8;
    const box = [[event.point.x - pad, event.point.y - pad], [event.point.x + pad, event.point.y + pad]];
    const layers = AIRCRAFT_LAYERS.filter((id) => this.map.getLayer(id));
    const hit = layers.length ? this.map.queryRenderedFeatures(box, { layers }) : [];
    const hex = hit[0]?.properties?.hex || null;
    this.onSelect(hex, { additive });
  }

  // Screen offset that keeps targets centred in the area overlays leave free.
  setInsetOffset(offset) {
    this.insetOffset = offset || null;
  }

  flyTo(center, zoom) {
    if (this.destroyed) return;
    this.map.easeTo({ center, zoom: zoom ?? this.map.getZoom(), duration: 600, ...(this.insetOffset ? { offset: this.insetOffset } : {}) });
  }

  panTo(center) {
    if (!this.destroyed) this.map.panTo(center, { duration: 400, ...(this.insetOffset ? { offset: this.insetOffset } : {}) });
  }

  zoomBy(delta) {
    if (!this.destroyed) this.map.easeTo({ zoom: this.map.getZoom() + delta, duration: 250 });
  }

  northUp() {
    if (!this.destroyed) this.map.easeTo({ bearing: 0, ...(this.mode3d ? {} : { pitch: 0 }), duration: 400 });
  }

  resize() {
    if (!this.destroyed) this.map.resize();
  }

  destroy() {
    if (this.destroyed) return;
    this.destroyed = true;
    this.creditsObserver?.disconnect();
    this.stopFallback?.();
    for (const timer of this.timers.values()) clearInterval(timer);
    this.timers.clear();
    if (this.ownsMap) {
      this.map.remove();
      return;
    }
    // Shared map: take back only what this engine added.
    const map = this.map;
    for (const [eventName, handler, layer] of this.handlers) {
      if (layer) map.off(eventName, layer, handler);
      else map.off(eventName, handler);
    }
    this.handlers = [];
    const quiet = (action) => { try { action(); } catch { /* the style may already be gone */ } };
    quiet(() => this.remove3d());
    quiet(() => {
      const style = map.getStyle?.();
      for (const layer of [...(style?.layers || [])].reverse()) {
        if (layer.id.startsWith("sw-") && !layer.id.startsWith("sw-base")) map.removeLayer(layer.id);
      }
      for (const sourceId of Object.keys(style?.sources || {})) {
        if (sourceId.startsWith("sw-") && sourceId !== "sw-base") map.removeSource(sourceId);
      }
    });
    quiet(() => {
      map.getContainer().classList.remove("live-map");
      map.getContainer().style.removeProperty("--live-credits");
    });
    quiet(() => map.removeControl(this.attribution));
    quiet(() => map.removeControl(this.scale));
    quiet(() => { map.getCanvas().style.cursor = ""; });
    map.setMaxPitch?.(this.restore.maxPitch);
    map.jumpTo?.({ bearing: this.restore.bearing, pitch: this.restore.pitch });
  }
}

export const OVERLAY_IDS = OVERLAYS.map((entry) => entry.id);
