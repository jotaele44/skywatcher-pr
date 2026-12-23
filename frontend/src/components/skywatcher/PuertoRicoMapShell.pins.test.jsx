import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// A stand-in map that records the handlers the evidence tools register, so a
// test can play the pointer over a pin. Pins project to x = lng * 10. Features
// in `under` are the ones under the pointer; `rendered` adds pins elsewhere.
const state = vi.hoisted(() => ({ handlers: [], under: [], rendered: [], styleLoad: null, lockRef: null }));

class FakeMap {
  constructor() {
    this.canvas = { style: {} };
    return new Proxy(this, {
      get: (target, name) => {
        if (name in target) return target[name];
        if (name === "then") return undefined;
        return () => undefined;
      },
    });
  }
  once(event, handler) { if (event === "style.load") state.styleLoad = handler; }
  on(event, layer, handler) { state.handlers.push({ event, layer: handler ? layer : null, handler: handler ?? layer }); }
  off(event, layer, handler) {
    const fn = handler ?? layer;
    state.handlers = state.handlers.filter((h) => h.handler !== fn);
  }
  getLayer(id) { return { id }; }
  getSource() { return { setData: () => {} }; }
  getCanvas() { return this.canvas; }
  getContainer() { return { clientWidth: 1000, clientHeight: 800 }; }
  getPitch() { return 0; }
  project([lng, lat]) { return { x: lng * 10, y: lat * 10 }; }
  queryRenderedFeatures(pointOrOptions, options) {
    const pool = options ? state.under : [...state.under, ...state.rendered];
    const layers = (options ?? pointOrOptions)?.layers ?? [];
    return pool.filter((feature) => layers.includes(feature.layer.id));
  }
}

vi.mock("maplibre-gl", () => ({ NavigationControl: class {}, AttributionControl: class {}, setWorkerUrl: () => {} }));
// The tools inside the panels are tested on their own; here they only hold the
// lock a drawing tool puts on map clicks.
vi.mock("./SpatialToolsPanel", () => ({
  useSpatialTools: ({ interactionLockRef }) => {
    state.lockRef = interactionLockRef;
    return { setMode: () => {} };
  },
  SpatialToolsPanel: () => null,
}));
vi.mock("./TrackTimeScrubber", () => ({ default: () => null }));
vi.mock("./GisViewerControls", () => ({ useGisViewer: () => ({ catalog: null }), GisViewerControls: () => null }));
vi.mock("./GisAnalysisPanel", () => ({ useGisAnalysis: () => ({}), GisAnalysisPanel: () => null }));

import PuertoRicoMapShell from "./PuertoRicoMapShell";
import { SharedMapHost, SharedMapProvider } from "@/map/SharedMap";
import { SharedMapStore } from "@/map/sharedMapStore";
import { OSM_STYLE, OSM_STYLE_ID } from "@/map/views";
import { installEvidenceLayers, toPointCollection } from "@/map/evidenceLayers";

const OSM = { styleKey: OSM_STYLE_ID, style: OSM_STYLE };
const ZONES = {
  type: "FeatureCollection",
  features: [{
    type: "Feature",
    geometry: { type: "Polygon", coordinates: [] },
    properties: { feature_id: "PR-Z1", name: "Roosevelt Roads", type: "restricted", operational_notes: null },
  }],
};
const EMPTY = { type: "FeatureCollection", features: [] };

// Rows as the view hands them over, and the features MapLibre makes of them:
// null properties dropped, nested values turned into JSON text.
const ROWS = [
  { observation_id: "OBS-1", callsign: "N101PR", observed_at: "2026-05-01T12:00:00Z", notes: null, qa_flags: ["late"], latitude: 10, longitude: 90 },
  { observation_id: "OBS-2", callsign: "N202PR", observed_at: "2026-05-01T12:05:00Z", notes: null, qa_flags: [], latitude: 10, longitude: 90 },
];
const pin = (row, id, layer = "observations-dot") => ({
  id,
  layer: { id: layer },
  geometry: { type: "Point", coordinates: [row.longitude, row.latitude] },
  properties: Object.fromEntries(
    Object.entries(row).filter(([, value]) => value != null).map(([key, value]) => [key, typeof value === "object" ? JSON.stringify(value) : value]),
  ),
});
const zone = { id: "PR-Z1", layer: { id: "zones-fill" }, geometry: { type: "Polygon", coordinates: [] }, properties: { feature_id: "PR-Z1", name: "Roosevelt Roads" } };

const fire = (event, layer, payload) => act(() => {
  state.handlers.filter((h) => h.event === event && h.layer === layer).forEach((h) => h.handler(payload));
});

async function renderShell({ insets = { top: 60, right: 0, bottom: 0, left: 240 } } = {}) {
  const store = new SharedMapStore({ maplibregl: { Map: FakeMap } });
  const view = render(
    <SharedMapProvider store={store}>
      <SharedMapHost visible />
      <PuertoRicoMapShell />
    </SharedMapProvider>,
  );
  await act(async () => {
    store.setInsets(insets);
    store.setEvidence({ observations: ROWS, airports: [], assets: [], routes: [] });
    store.activate("observations", OSM);
  });
  // The basemap finishes loading; the evidence tools attach and fetch polygons.
  await act(async () => { state.styleLoad?.(); });
  await act(async () => {});
  return { store, ...view };
}

beforeEach(() => {
  state.handlers = [];
  state.under = [];
  state.rendered = [];
  state.styleLoad = null;
  state.lockRef = null;
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async (url) => ({ ok: true, json: async () => (String(url).includes("infrastructure") ? ZONES : EMPTY) })));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("evidence map pin panel", () => {
  it("lays the panel over the full-window map, outside MapLibre's container", async () => {
    const { container, store } = await renderShell();
    const host = container.querySelector(".shared-map-host");
    const mapBox = screen.getByRole("region", { name: "Puerto Rico airspace map" });
    const overlay = container.querySelector(".shared-map-overlay");
    expect(store.getSnapshot().overlay).toBe(overlay);
    expect(overlay.parentElement).toBe(host);
    expect(mapBox.contains(overlay)).toBe(false);

    state.under = [pin(ROWS[0], 0)];
    fire("mousemove", "observations-dot", { point: { x: 900, y: 100 } });
    const panel = screen.getByRole("complementary", { name: "N101PR" });
    expect(overlay).toContainElement(panel);
    expect(mapBox.contains(panel)).toBe(false);
  });

  it("previews a hovered pin at once, clear of the chrome, on the side with fewer pins, with the whole record", async () => {
    await renderShell();
    state.under = [pin(ROWS[0], 0), pin(ROWS[1], 1)];
    state.rendered = [pin({ observation_id: "OBS-9", latitude: 20, longitude: 95 }, 9)];

    fire("mousemove", "observations-dot", { point: { x: 900, y: 100 } });

    const panel = screen.getByRole("complementary", { name: "N101PR" });
    expect(panel).toHaveAttribute("data-mode", "preview");
    // Free frame is x 240..1000: every pin is right of its middle.
    expect(panel).toHaveAttribute("data-side", "left");
    expect(panel.style.left).toBe("252px");
    expect(panel.style.top).toBe("72px");
    expect(within(panel).getByText("Observation · Preview")).toBeInTheDocument();
    expect(within(panel).getByText("1 / 2")).toBeInTheDocument();
    // `notes` is null in the row, so the map feature never had it.
    expect(within(panel).getByText("notes")).toBeInTheDocument();
    expect(within(panel).getByText("2026-05-01T12:00:00Z", { selector: ".pin-info__subtitle" })).toBeInTheDocument();
  });

  it("gives polygons no hover preview", async () => {
    await renderShell();
    expect(state.handlers.some((h) => h.event === "mousemove" && h.layer === "zones-fill")).toBe(false);
    expect(state.handlers.some((h) => h.event === "mousemove" && h.layer === "corridors-fill")).toBe(false);
    expect(state.handlers.some((h) => h.event === "mouseenter" && h.layer === "zones-fill")).toBe(true);
  });

  it("opens the full panel on click, on the pin the preview was stepped to", async () => {
    await renderShell();
    state.under = [pin(ROWS[0], 0), pin(ROWS[1], 1)];
    fire("mousemove", "observations-dot", { point: { x: 900, y: 100 } });
    fireEvent.click(screen.getByLabelText("Next location"));
    fire("click", null, { point: { x: 900, y: 100 } });

    const dialog = screen.getByRole("dialog", { name: "N202PR" });
    expect(dialog).toHaveAttribute("data-mode", "full");
    expect(within(dialog).getByText("2 / 2")).toBeInTheDocument();
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  });

  it("keeps the preview's side on click unless the full panel would cover the pin there", async () => {
    await renderShell({ insets: { top: 0, right: 0, bottom: 0, left: 0 } });
    // Frame x 0..1000: one pin on the left, two on the right, so the left is quieter.
    state.rendered = [pin({ observation_id: "OBS-8", latitude: 20, longitude: 90 }, 8), pin({ observation_id: "OBS-9", latitude: 20, longitude: 95 }, 9)];

    // x 450: clear of the 340px preview (12..352) and of the 420px panel (12..432).
    state.under = [pin({ ...ROWS[0], longitude: 45 }, 0)];
    fire("mousemove", "observations-dot", { point: { x: 450, y: 100 } });
    expect(screen.getByRole("complementary", { name: "N101PR" })).toHaveAttribute("data-side", "left");
    fire("click", null, { point: { x: 450, y: 100 } });
    expect(screen.getByRole("dialog", { name: "N101PR" })).toHaveAttribute("data-side", "left");
    fireEvent.click(screen.getByLabelText("Close location panel"));

    // x 380: clear of the preview, but the full panel on the left would cover it.
    state.under = [pin({ ...ROWS[1], longitude: 38 }, 1)];
    fire("mousemove", "observations-dot", { point: { x: 380, y: 100 } });
    expect(screen.getByRole("complementary", { name: "N202PR" })).toHaveAttribute("data-side", "left");
    fire("click", null, { point: { x: 380, y: 100 } });
    expect(screen.getByRole("dialog", { name: "N202PR" })).toHaveAttribute("data-side", "right");
  });

  it("opens the full panel for a restricted zone with the record the backend sent", async () => {
    await renderShell();
    state.under = [zone];
    fire("click", null, { point: { x: 500, y: 300 } });

    const dialog = screen.getByRole("dialog", { name: "Roosevelt Roads" });
    expect(within(dialog).getByText("Restricted zone · Details")).toBeInTheDocument();
    expect(within(dialog).getByText("operational_notes")).toBeInTheDocument();
  });

  it("opens the pin, not the zone under it, when both are clicked", async () => {
    await renderShell();
    state.under = [zone, pin(ROWS[0], 0)];
    fire("click", null, { point: { x: 900, y: 100 } });

    expect(screen.getByRole("dialog", { name: "N101PR" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Next location")).not.toBeInTheDocument();
  });

  it("keeps the preview while the pointer is on it and lets it go after the grace period", async () => {
    await renderShell();
    vi.useFakeTimers();
    state.under = [pin(ROWS[0], 0)];
    fire("mousemove", "observations-dot", { point: { x: 900, y: 100 } });
    fire("mouseleave", "observations-dot", {});
    fireEvent.mouseEnter(screen.getByRole("complementary"));
    act(() => vi.advanceTimersByTime(2000));
    expect(screen.getByRole("complementary")).toBeInTheDocument();

    fireEvent.mouseLeave(screen.getByRole("complementary"));
    act(() => vi.advanceTimersByTime(2000));
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  });

  it("stays out of the way while a spatial or GIS tool is drawing", async () => {
    await renderShell();
    state.lockRef.current = true;
    state.under = [pin(ROWS[0], 0)];
    fire("mousemove", "observations-dot", { point: { x: 900, y: 100 } });
    fire("click", null, { point: { x: 900, y: 100 } });
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("closes when the view changes or the view's page goes away", async () => {
    const { store } = await renderShell();
    state.under = [pin(ROWS[0], 0)];
    fire("click", null, { point: { x: 900, y: 100 } });
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    await act(async () => store.activate("routes", OSM));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fire("click", null, { point: { x: 900, y: 100 } });
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await act(async () => store.deactivate("routes"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("evidence layers under the pointer", () => {
  it("gives every pin its own feature id, so pins at one position stay apart", () => {
    const { features } = toPointCollection([ROWS[0], { observation_id: "OBS-X", latitude: null, longitude: 1 }, ROWS[1]]);
    expect(features.map((feature) => feature.id)).toEqual([0, 2]);
    expect(features[0].geometry.coordinates).toEqual(features[1].geometry.coordinates);
  });

  it("takes zone and corridor feature ids from the backend's ids", () => {
    const sources = {};
    const map = { getSource: (id) => sources[id], addSource: (id, spec) => { sources[id] = spec; }, getLayer: () => null, addLayer: () => {} };
    installEvidenceLayers(map, {
      rows: { observations: [], airports: [], assets: [], routes: [] },
      show: { zones: true, corridors: true, heatmap: false, municipios: false },
    });
    expect(sources.zones.promoteId).toBe("feature_id");
    expect(sources.corridors.promoteId).toBe("corridor_id");
  });
});
