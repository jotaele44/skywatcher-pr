import { describe, expect, it, vi } from "vitest";
import { SharedMapStore, insetOffset } from "./sharedMapStore";
import { defaultBasemapFor, mapViewForPath, OSM_STYLE, OSM_STYLE_ID } from "./views";

class FakeMap {
  static created = 0;
  constructor(options) {
    FakeMap.created += 1;
    this.options = options;
    this.style = options.style;
    this.once = vi.fn((event, handler) => { this.pending = handler; });
    this.setStyle = vi.fn((style) => { this.style = style; });
    this.easeTo = vi.fn();
    this.remove = vi.fn();
  }
  getStyle() { return this.style; }
  getZoom() { return 8; }
  loadStyle() { this.pending?.(); }
}

function makeStore() {
  FakeMap.created = 0;
  const store = new SharedMapStore({ maplibregl: { Map: FakeMap } });
  store.setContainer({});
  return store;
}

const osm = { styleKey: OSM_STYLE_ID, style: OSM_STYLE };

describe("SharedMapStore", () => {
  it("builds one map and keeps it across views", () => {
    const store = makeStore();
    store.activate("observations", osm);
    const map = store.getSnapshot().map;
    store.map.loadStyle();
    store.deactivate("observations");
    store.activate("routes", osm);
    store.activate("console", defaultBasemapFor("console"));
    store.activate("airports", osm);

    expect(FakeMap.created).toBe(1);
    expect(store.getSnapshot().map).toBe(map);
  });

  it("replaces the style only when the basemap changes, and signals a reinstall", () => {
    const store = makeStore();
    store.activate("observations", osm);
    store.map.loadStyle();
    const firstEpoch = store.getSnapshot().epoch;
    expect(store.getSnapshot().ready).toBe(true);

    store.activate("routes", osm);
    expect(store.map.setStyle).not.toHaveBeenCalled();
    expect(store.getSnapshot().ready).toBe(true);
    expect(store.getSnapshot().epoch).toBe(firstEpoch);

    store.activate("console", defaultBasemapFor("console"));
    expect(store.map.setStyle).toHaveBeenCalledTimes(1);
    expect(store.map.setStyle.mock.calls[0][1]).toEqual({ diff: false });
    expect(store.getSnapshot().ready).toBe(false);
    store.map.loadStyle();
    expect(store.getSnapshot().ready).toBe(true);
    expect(store.getSnapshot().epoch).toBe(firstEpoch + 1);
  });

  it("starts the console on a style with no network reference", () => {
    const store = makeStore();
    store.activate("console", defaultBasemapFor("console"));
    expect(JSON.stringify(store.map.options.style)).not.toMatch(/https?:/);
  });

  it("refuses a networked style for an offline view", () => {
    const store = makeStore();
    expect(() => store.activate("console", { ...osm, offline: true })).toThrow(/forbidden network/);
    expect(FakeMap.created).toBe(0);
  });

  it("reports an error instead of a ready map when an offline view ends up on a networked style", () => {
    const store = makeStore();
    store.activate("console", defaultBasemapFor("console"));
    store.map.style = OSM_STYLE;
    store.map.loadStyle();
    expect(store.getSnapshot().ready).toBe(false);
    expect(store.getSnapshot().error).toBeInstanceOf(Error);
  });

  it("waits for the host element before building the map", () => {
    FakeMap.created = 0;
    const store = new SharedMapStore({ maplibregl: { Map: FakeMap } });
    store.activate("observations", osm);
    expect(FakeMap.created).toBe(0);
    store.setContainer({});
    expect(FakeMap.created).toBe(1);
  });

  it("reports a missing engine or WebGL as an error, not a crash", () => {
    const store = new SharedMapStore();
    store.setContainer({});
    store.activate("observations", osm);
    expect(store.getSnapshot().error).toBeInstanceOf(Error);
    expect(store.getSnapshot().map).toBeNull();
  });

  it("turns overlay insets into a camera offset, never a resize", () => {
    const store = makeStore();
    store.activate("observations", osm);
    store.setInsets({ top: 60, right: 320, bottom: 300, left: 0 });
    expect(insetOffset(store.getSnapshot().insets)).toEqual([-160, -120]);
    store.flyTo({ center: [-66, 18], minZoom: 11 });
    expect(store.map.easeTo).toHaveBeenCalledWith(expect.objectContaining({ center: [-66, 18], zoom: 11, offset: [-160, -120] }));
  });

  it("publishes the host's overlay layer once, for panels that float on the map", () => {
    const store = makeStore();
    const listener = vi.fn();
    store.subscribe(listener);
    const layer = {};
    store.setOverlay(layer);
    store.setOverlay(layer);
    expect(store.getSnapshot().overlay).toBe(layer);
    expect(listener).toHaveBeenCalledTimes(1);
    store.setOverlay(null);
    expect(store.getSnapshot().overlay).toBeNull();
  });

  it("keeps the evidence identity when the same rows are handed over again", () => {
    const store = makeStore();
    const rows = [{ id: 1 }];
    store.setEvidence({ observations: rows, airports: [], assets: [], routes: [], diagnostic: true });
    const first = store.getSnapshot().evidence;
    store.setEvidence({ observations: rows, airports: [], assets: [], routes: [], diagnostic: true });
    expect(store.getSnapshot().evidence).toBe(first);
  });
});

describe("map views", () => {
  it("keys views by the contract routes", () => {
    expect(mapViewForPath("/live")?.id).toBe("live");
    expect(mapViewForPath("/console")?.id).toBe("console");
    expect(mapViewForPath("/observations")?.id).toBe("observations");
    expect(mapViewForPath("/ocean")?.id).toBe("ocean");
    expect(mapViewForPath("/")).toBeFalsy();
    expect(mapViewForPath("/readiness")).toBeFalsy();
  });
});
