import { describe, expect, it, vi } from "vitest";
import { OCEAN_LAYERS, OCEAN_SOURCES, VesselLayers, arrowImage } from "./vesselLayers";

class FakeMap {
  constructor() {
    this.sources = { osm: {} };
    this.layers = ["bg", "osm"];
    this.images = new Set();
    this.controls = [];
    this.handlers = [];
    this.canvas = { style: { cursor: "" } };
    this.hits = [];
  }
  addSource(id) { this.sources[id] = { setData: vi.fn() }; }
  getSource(id) { return this.sources[id]; }
  removeSource(id) { delete this.sources[id]; }
  addLayer({ id }) { this.layers.push(id); }
  getLayer(id) { return this.layers.includes(id) ? { id } : undefined; }
  removeLayer(id) { this.layers = this.layers.filter((x) => x !== id); }
  hasImage(id) { return this.images.has(id); }
  addImage(id) { this.images.add(id); }
  removeImage(id) { this.images.delete(id); }
  addControl(control) { this.controls.push(control); }
  removeControl(control) { this.controls = this.controls.filter((x) => x !== control); }
  on(event, a, b) { this.handlers.push([event, b || a, b ? a : undefined]); }
  off(event, a, b) {
    this.handlers = this.handlers.filter(([e, h, l]) => !(e === event && h === (b || a) && l === (b ? a : undefined)));
  }
  getCanvas() { return this.canvas; }
  queryRenderedFeatures() { return this.hits; }
}
const maplibregl = { NavigationControl: class {}, AttributionControl: class {}, ScaleControl: class {} };

describe("vessel layers", () => {
  it("removes exactly what it added", () => {
    const map = new FakeMap();
    const layers = new VesselLayers({ maplibregl, map });
    expect(map.layers).toEqual(["bg", "osm", ...OCEAN_LAYERS]);
    expect(Object.keys(map.sources)).toEqual(["osm", ...OCEAN_SOURCES]);
    expect(map.controls).toHaveLength(3);

    layers.destroy();
    layers.destroy();
    expect([map.layers, Object.keys(map.sources), map.controls, map.handlers, map.images.size]).toEqual([["bg", "osm"], ["osm"], [], [], 0]);
  });

  it("survives a style that another view already replaced", () => {
    const map = new FakeMap();
    const layers = new VesselLayers({ maplibregl, map });
    map.layers = [];
    map.sources = {};
    map.images.clear();
    expect(() => layers.destroy()).not.toThrow();
    expect(() => layers.setVessels({})).not.toThrow();
  });

  it("selects the vessel under the pointer and clears on open water", () => {
    const map = new FakeMap();
    const onSelect = vi.fn();
    new VesselLayers({ maplibregl, map, onSelect });
    const click = map.handlers.find(([event, , layer]) => event === "click" && !layer)[1];
    map.hits = [{ properties: { mmsi: "338000001" } }];
    click({ point: { x: 1, y: 1 } });
    map.hits = [];
    click({ point: { x: 1, y: 1 } });
    expect(onSelect.mock.calls).toEqual([["338000001"], [null]]);
  });

  it("draws an arrow that is solid in the middle and clear at the corners", () => {
    const { width, height, data } = arrowImage();
    const alpha = (x, y) => data[(y * width + x) * 4 + 3];
    expect(data).toHaveLength(width * height * 4);
    expect(alpha(width / 2, height / 2)).toBeGreaterThan(191);
    expect(alpha(0, 0)).toBe(0);
    // Narrow at the bow, wide at the stern.
    expect(alpha(width / 2 - 5, 9)).toBeLessThan(alpha(width / 2 - 5, height - 12));
  });
});
