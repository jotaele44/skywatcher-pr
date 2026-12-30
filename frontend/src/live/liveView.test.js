import { describe, expect, it, vi } from "vitest";
import { createElevationLookup, decodeTerrarium, tilePixel } from "./elevation";
import { DEFAULT_SETTINGS, normalizeSettings, togglePanel } from "./liveSettings";
import { normalizeFilters } from "./filters";
import { tiltedBounds } from "./geo";
import { toMgrs } from "./mgrs";
import { decodeView, encodeView } from "./shareView";
import { altitudeMeters, anchoredMatrix, mercatorPoint, projectToScreen } from "./aircraft3d";

describe("the view in the page address", () => {
  it("comes back the same", () => {
    const filters = normalizeFilters({ altMin: 1000, feeds: ["opensky"], text: "coast & guard", area: [[-66, 18], [-65, 18], [-65, 19]] });
    const query = encodeView({
      view: { center: [-66.1234, 18.4321], zoom: 9.25, bearing: 30, pitch: 60 },
      baseLayer: "ofm_dark", overlays: ["tfrs", "sua"], mode3d: true, filters, replayTs: Date.parse("2026-12-29T14:05:10Z"),
    });
    expect(decodeView(`?${query}`)).toEqual({
      camera: { center: [-66.1234, 18.4321], zoom: 9.25, bearing: 30, pitch: 60 },
      baseLayer: "ofm_dark", overlays: ["tfrs", "sua"], mode3d: true, filters, replayTs: Date.parse("2026-12-29T14:05:10Z"),
    });
  });

  it("ignores what it cannot read", () => {
    expect(decodeView("")).toEqual({});
    expect(decodeView("?at=99,-66,8&filter={oops&time=soon")).toEqual({});
    expect(decodeView("?at=18,-66,8&tilt=400").camera.pitch).toBe(75);
  });
});

describe("panels", () => {
  it("remembers each one, and opens one sheet at a time on a phone", () => {
    const desktop = togglePanel(DEFAULT_SETTINGS.panels, "filters");
    expect(normalizeSettings({ panels: { ...desktop, timeline: true } }).panels).toMatchObject({ filters: true, timeline: true, strip: true });
    const phone = togglePanel({ ...desktop, card: true }, "timeline", { compact: true });
    expect(phone).toMatchObject({ timeline: true, filters: false, card: false, strip: true });
    expect(togglePanel(desktop, "strip", { compact: true })).toMatchObject({ strip: false, filters: true });
  });
});

describe("cursor readout", () => {
  // Reference values from the NGA GEOTRANS library (Python package "mgrs").
  it.each([
    [18.22, -66.45, "19QGA 69685 16403"],
    [18.4394, -66.0018, "19QHA 16718 41422"],
    [18.2, -65.5, "20QKF 35575 14115"],
    [-33.86, 151.2, "56HLH 33491 51909"],
    [60.39, 5.32, "32VKN 97230 00510"],
    [38.8977, -77.0365, "18SUJ 23394 07395"],
  ])("%f, %f is %s", (lat, lon, expected) => expect(toMgrs(lat, lon)).toBe(expected));

  it("has no grid reference near the poles", () => expect(toMgrs(88, 0)).toBe(""));

  it("reads ground height from one cached elevation tile", async () => {
    const data = new Uint8ClampedArray(256 * 256 * 4).fill(0);
    const { px, py } = tilePixel(-66.6, 18.17);
    data.set([133, 100, 0, 255], (py * 256 + px) * 4);
    const load = vi.fn(async () => data);
    const lookup = createElevationLookup(load);
    expect(await lookup(-66.6, 18.17)).toBe(decodeTerrarium(133, 100, 0));
    await lookup(-66.6, 18.17);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("says nothing rather than zero when the tile fails", async () => {
    expect(await createElevationLookup(async () => { throw new Error("offline"); })(-66, 18)).toBeNull();
  });
});

describe("3D geometry", () => {
  it("keeps heights in proportion to ground distance", () => {
    const [x0, y0] = mercatorPoint(-66, 18);
    const [x1, , z] = mercatorPoint(-65.99, 18, 0.01 * 111_319.49 * Math.cos((18 * Math.PI) / 180));
    expect(z / (x1 - x0)).toBeCloseTo(1, 3);
    expect(y0).toBeGreaterThan(0);
    expect(altitudeMeters("ground")).toBe(0);
    expect(altitudeMeters(null)).toBeNull();
    expect(altitudeMeters(10000)).toBeCloseTo(3048);
  });

  it("projects the same with and without the anchor, and drops points behind the camera", () => {
    const matrix = [2, 0, 0, 0, 0, -2, 0, 0.5, 0, 0, 1, 1, -1, 1, 0, 1];
    const point = [0.6, 0.4, 0.1];
    const plain = projectToScreen(matrix, point, 800, 600);
    const anchored = projectToScreen(anchoredMatrix(matrix, [0.5, 0.5]), [0.1, -0.1, 0.1], 800, 600);
    expect(anchored.x).toBeCloseTo(plain.x, 3);
    expect(anchored.y).toBeCloseTo(plain.y, 3);
    expect(projectToScreen(matrix, [0, -4, 0], 800, 600)).toBeNull();
  });

  it("does not ask for aircraft out to the horizon of a tilted map", () => {
    const view = { bounds: [-90, 0, -40, 60], center: [-66, 18] };
    expect(tiltedBounds({ ...view, pitch: 0 })).toEqual(view.bounds);
    expect(tiltedBounds({ ...view, pitch: 60 })).toEqual([-71, 14, -61, 22]);
  });
});
