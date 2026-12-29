// OceanWatcher's layers on the application's shared map (ADR-0004). The
// controller adds its own sources, layers, controls and handlers and removes
// exactly those in destroy(); it never touches the map's basemap or camera.
import { SDF_RADIUS, maskToSdf } from "../live/aircraftIcons.js";

const EMPTY = Object.freeze({ type: "FeatureCollection", features: [] });
const ARROW = "ocean-arrow";
const ARROW_SIZE = 40;

export const OCEAN_LAYERS = Object.freeze(["ocean-track-line", "ocean-track-points", "ocean-vessel-dots", "ocean-vessel-arrows"]);
export const OCEAN_SOURCES = Object.freeze(["ocean-track", "ocean-vessels"]);
const CLICKABLE = ["ocean-vessel-dots", "ocean-vessel-arrows"];
const CLICK_PAD = 8;

// A hull outline pointing up, as a signed distance field MapLibre can tint.
export function arrowImage() {
  const inner = ARROW_SIZE - SDF_RADIUS * 2;
  const mask = new Float32Array(ARROW_SIZE * ARROW_SIZE);
  for (let y = 0; y < inner; y += 1) {
    const down = (y + 0.5) / inner;
    // Bow to beam over the first 45 %, then a straight hull.
    const half = (inner / 3.4) * Math.min(1, down / 0.45);
    for (let x = 0; x < inner; x += 1) {
      if (Math.abs(x + 0.5 - inner / 2) <= half) mask[(y + SDF_RADIUS) * ARROW_SIZE + x + SDF_RADIUS] = 1;
    }
  }
  return { width: ARROW_SIZE, height: ARROW_SIZE, data: maskToSdf(mask, ARROW_SIZE, ARROW_SIZE) };
}

export class VesselLayers {
  /**
   * @param {object} options
   * @param {any} options.maplibregl
   * @param {any} options.map - the shared map, with its style loaded
   * @param {(mmsi: string | null) => void} [options.onSelect]
   */
  constructor({ maplibregl, map, onSelect = () => {} }) {
    this.map = map;
    this.onSelect = onSelect;
    this.handlers = [];
    this.controls = [];
    this.destroyed = false;

    if (!map.hasImage(ARROW)) map.addImage(ARROW, arrowImage(), { sdf: true, pixelRatio: 2 });
    for (const id of OCEAN_SOURCES) map.addSource(id, { type: "geojson", data: EMPTY });
    const outline = ["case", ["get", "selected"], "#ffffff", "#0b1622"];
    const opacity = ["case", ["any", ["get", "fresh"], ["get", "selected"]], 1, 0.4];
    map.addLayer({
      id: "ocean-track-line", type: "line", source: "ocean-track", filter: ["==", ["geometry-type"], "LineString"],
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#ffffff", "line-width": 2, "line-opacity": 0.85 },
    });
    map.addLayer({
      id: "ocean-track-points", type: "circle", source: "ocean-track", filter: ["==", ["geometry-type"], "Point"],
      paint: { "circle-radius": 2.5, "circle-color": "#ffffff" },
    });
    map.addLayer({
      id: "ocean-vessel-dots", type: "circle", source: "ocean-vessels", filter: ["!=", ["get", "moving"], true],
      paint: {
        "circle-radius": ["case", ["get", "selected"], 7, 4.5], "circle-color": ["get", "color"], "circle-opacity": opacity,
        "circle-stroke-color": outline, "circle-stroke-width": ["case", ["get", "selected"], 2.5, 1], "circle-stroke-opacity": opacity,
      },
    });
    map.addLayer({
      id: "ocean-vessel-arrows", type: "symbol", source: "ocean-vessels", filter: ["==", ["get", "moving"], true],
      layout: {
        "icon-image": ARROW, "icon-size": ["case", ["get", "selected"], 1.5, 1.1], "icon-rotate": ["get", "direction"],
        "icon-rotation-alignment": "map", "icon-allow-overlap": true, "icon-ignore-placement": true,
      },
      paint: { "icon-color": ["get", "color"], "icon-halo-color": outline, "icon-halo-width": ["case", ["get", "selected"], 2, 1] },
    });

    this.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    this.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");
    this.addControl(new maplibregl.ScaleControl({ unit: "nautical", maxWidth: 110 }), "bottom-left");
    this.on("click", (event) => this.handleClick(event));
    for (const layer of CLICKABLE) {
      this.on("mouseenter", () => { map.getCanvas().style.cursor = "pointer"; }, layer);
      this.on("mouseleave", () => { map.getCanvas().style.cursor = ""; }, layer);
    }
  }

  addControl(control, position) {
    this.map.addControl(control, position);
    this.controls.push(control);
  }

  on(event, handler, layer) {
    if (layer) this.map.on(event, layer, handler);
    else this.map.on(event, handler);
    this.handlers.push([event, handler, layer]);
  }

  setVessels(collection) {
    if (!this.destroyed) this.map.getSource("ocean-vessels")?.setData(collection);
  }

  setTrack(collection) {
    if (!this.destroyed) this.map.getSource("ocean-track")?.setData(collection || EMPTY);
  }

  handleClick({ point }) {
    const box = [[point.x - CLICK_PAD, point.y - CLICK_PAD], [point.x + CLICK_PAD, point.y + CLICK_PAD]];
    const hits = this.map.queryRenderedFeatures(box, { layers: CLICKABLE });
    this.onSelect(hits[0]?.properties?.mmsi || null);
  }

  destroy() {
    if (this.destroyed) return;
    this.destroyed = true;
    const { map } = this;
    for (const [event, handler, layer] of this.handlers) {
      if (layer) map.off(event, layer, handler);
      else map.off(event, handler);
    }
    for (const control of this.controls) map.removeControl(control);
    map.getCanvas().style.cursor = "";
    // Another view may already have replaced the style, and these with it.
    for (const id of [...OCEAN_LAYERS].reverse()) if (map.getLayer(id)) map.removeLayer(id);
    for (const id of OCEAN_SOURCES) if (map.getSource(id)) map.removeSource(id);
    if (map.hasImage(ARROW)) map.removeImage(ARROW);
  }
}
