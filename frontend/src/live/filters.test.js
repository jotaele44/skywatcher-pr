import { describe, expect, it } from "vitest";
import { normalizeAircraft } from "./aircraftModel";
import { NO_FILTERS, activeFilterCount, applyFilters, insideArea, normalizeFilters } from "./filters";

const fleet = [
  { hex: "aaaaaa", flight: "AAL1", t: "B738", category: "A3", alt_baro: 36000, gs: 430, lat: 18.4, lon: -66, type: "adsb_icao", sources: ["adsbfi"], ownOp: "American Airlines" },
  { hex: "bbbbbb", flight: "COAST1", t: "H60", dbFlags: 1, alt_baro: 800, gs: 90, lat: 18.45, lon: -67.1, type: "mlat", sources: ["adsblol", "adsbfi"] },
  { hex: "cccccc", r: "N1PR", t: "C172", category: "A1", alt_baro: "ground", gs: 5, lat: 18.45, lon: -66.1, type: "adsb_icao", sources: ["opensky"] },
  { hex: "dddddd", lat: 18, lon: -66.5, type: "tisb_other", sources: ["adsbfi"] },
].map((raw) => normalizeAircraft(raw));
const shown = (patch, options) => applyFilters(fleet, normalizeFilters(patch), options).shown.map((ac) => ac.hex[0]).join("");

describe("live filters", () => {
  it("shows everything with no filter set", () => {
    expect(shown({})).toBe("abcd");
    expect(activeFilterCount(NO_FILTERS)).toBe(0);
  });

  it.each([
    [{ altMin: 10000 }, "a"],
    [{ altMax: 1000 }, "bc"], // on the ground counts as 0 ft; no altitude reported counts as unknown
    [{ speedMin: 50, speedMax: 100 }, "b"],
    [{ text: "american" }, "a"],
    [{ text: "n1pr c172" }, "c"],
    [{ categories: ["helicopter", "prop"] }, "bc"],
    [{ feeds: ["adsblol"] }, "b"],
    [{ positionTypes: ["mlat", "tisb"] }, "bd"],
    [{ ground: "air" }, "abd"],
    [{ ground: "ground" }, "c"],
    [{ military: "only" }, "b"],
    [{ military: "hide" }, "acd"],
    [{ area: [[-67.5, 18.2], [-66.9, 18.2], [-66.9, 18.6], [-67.5, 18.6]] }, "b"],
    [{ altMax: 1000, military: "hide" }, "c"],
  ])("%j shows %s", (patch, expected) => {
    expect(shown(patch)).toBe(expected);
    expect(activeFilterCount(normalizeFilters(patch))).toBeGreaterThan(0);
  });

  it("counts what it hides and never hides a selected aircraft", () => {
    const answer = applyFilters(fleet, normalizeFilters({ military: "only" }), { selected: new Set(["aaaaaa"]) });
    expect(answer.shown).toHaveLength(2);
    expect(answer.hidden).toHaveLength(2);
    expect(shown({}, { isolate: true, selected: new Set(["cccccc"]) })).toBe("c");
  });

  it("drops values it does not know, as from a damaged link", () => {
    expect(normalizeFilters({ altMin: "x", speedMax: -4, feeds: ["evil"], ground: "?", area: [[1, 2]], text: 5 })).toEqual(NO_FILTERS);
  });

  it("follows a concave area's outline", () => {
    const notch = [[0, 0], [4, 0], [4, 4], [2, 1], [0, 4]];
    expect(insideArea(2, 0.5, notch)).toBe(true);
    expect(insideArea(2, 3, notch)).toBe(false);
  });
});
