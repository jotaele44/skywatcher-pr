import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// A stand-in map that records what the evidence tools do to the imported-track
// source and layers.
const state = vi.hoisted(() => ({ styleLoad: null, data: {}, fits: [], visibility: {}, sources: {}, layers: {} }));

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
  on() {}
  off() {}
  addSource(id, spec) { state.sources[id] = spec; }
  addLayer(spec) { state.layers[spec.id] = spec; state.visibility[spec.id] = spec.layout?.visibility ?? "visible"; }
  getLayer(id) { return state.layers[id] ? { id } : undefined; }
  getSource(id) { return state.sources[id] ? { setData: (data) => { state.data[id] = data; } } : undefined; }
  setLayoutProperty(id, key, value) { if (key === "visibility") state.visibility[id] = value; }
  fitBounds(bounds, options) { state.fits.push({ bounds, options }); }
  getCanvas() { return this.canvas; }
  getContainer() { return { clientWidth: 1000, clientHeight: 800 }; }
  getPitch() { return 0; }
  queryRenderedFeatures() { return []; }
}

vi.mock("maplibre-gl", () => ({ NavigationControl: class {}, AttributionControl: class {}, setWorkerUrl: () => {} }));
vi.mock("./SpatialToolsPanel", () => ({ useSpatialTools: () => ({ setMode: () => {} }), SpatialToolsPanel: () => null }));
vi.mock("./TrackTimeScrubber", () => ({ default: () => null }));
vi.mock("./GisViewerControls", () => ({ useGisViewer: () => ({ catalog: null }), GisViewerControls: () => null }));
vi.mock("./GisAnalysisPanel", () => ({ useGisAnalysis: () => ({}), GisAnalysisPanel: () => null }));

import PuertoRicoMapShell from "./PuertoRicoMapShell";
import { SharedMapHost, SharedMapProvider } from "@/map/SharedMap";
import { SharedMapStore } from "@/map/sharedMapStore";
import { OSM_STYLE, OSM_STYLE_ID } from "@/map/views";
import { gisSourceIdFor, importedTrackParam, lineBounds } from "@/map/evidenceLayers";

const OSM = { styleKey: OSM_STYLE_ID, style: OSM_STYLE };
const EMPTY = { type: "FeatureCollection", features: [] };
const TRACK = {
  type: "Feature",
  id: "11",
  geometry: { type: "LineString", coordinates: [[-66.1, 18.4], [-66.05, 18.44], [-66.0, 18.46]] },
  properties: { track_id: 11, time_basis: "timestamped", callsign_raw: "TEST1", source_filename: "n1.kml" },
};
const LAYER = { type: "FeatureCollection", gis_layer: { layer_id: "imported_tracks", exists: true }, features: [TRACK] };

let importedResponses;

// The page chrome hosts the tool toggles and panels; here two plain elements do.
function slotElements() {
  const toggles = document.createElement("div");
  const panels = document.createElement("div");
  document.body.append(toggles, panels);
  return { toggles, panels };
}

async function openLayers() {
  const toggle = screen.getByRole("button", { name: "Layers" });
  if (toggle.getAttribute("aria-pressed") !== "true" && toggle.getAttribute("aria-expanded") !== "true") {
    fireEvent.click(toggle);
  }
  return screen.findByRole("button", { name: "Imported tracks" });
}

async function renderShell(entry = "/routes") {
  const store = new SharedMapStore({ maplibregl: { Map: FakeMap } });
  const slots = slotElements();
  const view = render(
    <MemoryRouter initialEntries={[entry]}>
      <SharedMapProvider store={store}>
        <SharedMapHost visible />
        <PuertoRicoMapShell />
      </SharedMapProvider>
    </MemoryRouter>,
  );
  await act(async () => {
    store.setSlots(slots);
    store.setEvidence({ observations: [], airports: [], assets: [], routes: [] });
    store.activate("routes", OSM);
  });
  await act(async () => { state.styleLoad?.(); });
  await act(async () => {});
  return { store, ...view };
}

const importedFetches = () => fetch.mock.calls.filter(([url]) => String(url).includes("imported_tracks"));

beforeEach(() => {
  Object.assign(state, { styleLoad: null, data: {}, fits: [], visibility: {}, sources: {}, layers: {} });
  localStorage.clear();
  importedResponses = [];
  vi.stubGlobal("fetch", vi.fn(async (url) => {
    if (String(url).includes("/gis/layers/imported_tracks.geojson")) {
      const next = importedResponses.shift() ?? { ok: true, body: LAYER };
      return { ok: next.ok, status: next.status ?? 200, json: async () => next.body };
    }
    return { ok: true, json: async () => EMPTY };
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("imported tracks on the evidence map", () => {
  it("installs the layer hidden and fetches nothing until asked", async () => {
    await renderShell();
    expect(state.sources["imported-tracks"].promoteId).toBe("track_id");
    expect(state.layers["imported-tracks-line"].filter).toEqual(["==", ["get", "time_basis"], "timestamped"]);
    expect(state.layers["imported-tracks-untimed"].paint["line-dasharray"]).toEqual([2, 2]);
    expect(state.visibility["imported-tracks-line"]).toBe("none");
    expect(importedFetches()).toHaveLength(0);
  });

  it("opens a linked track: turns the layer on, draws it and fits the map to it", async () => {
    await renderShell("/routes?imported_track=11");
    await waitFor(() => expect(state.fits).toHaveLength(1));
    expect(importedFetches()).toHaveLength(1);
    expect(state.data["imported-tracks"].features).toEqual([TRACK]);
    expect(state.visibility["imported-tracks-line"]).toBe("visible");
    expect(state.visibility["imported-tracks-untimed"]).toBe("visible");
    expect(state.fits[0].bounds).toEqual([[-66.1, 18.4], [-66.0, 18.46]]);
  });

  it("toggles from the Layers panel, reports a failure and retries", async () => {
    importedResponses = [{ ok: false, status: 503, body: {} }];
    await renderShell();
    const chip = await openLayers();
    expect(chip).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(chip);
    expect(await screen.findByRole("alert")).toHaveTextContent("Imported tracks unavailable. HTTP 503");

    fireEvent.click(screen.getByRole("button", { name: "Retry imported tracks" }));
    expect(await screen.findByText(/1 imported track\(s\) drawn/)).toBeInTheDocument();
    expect(screen.getByText("Imported track (timed)")).toBeInTheDocument();
    expect(state.data["imported-tracks"].features).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: "Imported tracks" }));
    expect(state.visibility["imported-tracks-line"]).toBe("none");
    expect(state.data["imported-tracks"]).toEqual(EMPTY);
  });

  it("says how many tracks the map draws simplified and where the full geometry is", async () => {
    const thinned = { ...TRACK, id: "12", properties: { ...TRACK.properties, track_id: 12, simplified: true } };
    importedResponses = [{ ok: true, body: { ...LAYER, features: [TRACK, thinned] } }];
    await renderShell();
    fireEvent.click(await openLayers());
    const status = await screen.findByText(/2 imported track\(s\) drawn/);
    expect(status).toHaveTextContent("1 drawn simplified (points evenly thinned for the map)");
    expect(status).toHaveTextContent("Download GeoJSON has every point");
  });

  it("says so when a linked track is not on the layer", async () => {
    importedResponses = [{ ok: true, body: { ...LAYER, features: [] } }];
    await renderShell("/routes?imported_track=99");
    await openLayers();
    expect(await screen.findByText("Imported track #99 is not on the map layer.")).toBeInTheDocument();
    expect(state.fits).toHaveLength(0);
  });
});

describe("imported track helpers", () => {
  it("maps the GIS catalog layer to the map source", () => {
    expect(gisSourceIdFor("imported_tracks")).toBe("imported-tracks");
  });

  it("reads only a positive integer track id from the link", () => {
    expect(importedTrackParam("?imported_track=11")).toBe(11);
    expect(importedTrackParam("?imported_track=0")).toBeNull();
    expect(importedTrackParam("?imported_track=1e3")).toBeNull();
    expect(importedTrackParam("")).toBeNull();
  });

  it("bounds a line and ignores unusable coordinates", () => {
    expect(lineBounds(TRACK)).toEqual([[-66.1, 18.4], [-66.0, 18.46]]);
    expect(lineBounds({ geometry: { type: "LineString", coordinates: [[null, 1], ["x", 2]] } })).toBeNull();
    expect(lineBounds({ geometry: { type: "Point", coordinates: [1, 2] } })).toBeNull();
  });
});
