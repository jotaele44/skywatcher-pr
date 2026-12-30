import { describe, expect, it } from "vitest";
import {
  filterVessels, formatAge, formatBearing, isFresh, isMoving, navStatusLabel, summarize, trackCollection, vesselClass, vesselCollection, vesselName,
} from "./vesselModel";

const NOW = Date.parse("2026-12-29T20:00:00Z");
const vessel = (extra = {}) => ({
  mmsi: "338000001", vessel_name: "SYNTHETIC ONE", observed_at: "2026-12-29T19:50:00Z", lat: 18.5, lon: -66.1,
  sog_kn: 10, cog_deg: 90, heading_deg: 85, ship_type: 70, call_sign: null, imo: null, destination: "SAN JUAN", ...extra,
});

describe("vessel model", () => {
  it("never calls an old position under way, whatever speed it reported", () => {
    expect(isMoving(vessel(), NOW)).toBe(true);
    const old = vessel({ observed_at: "2026-12-29T19:29:00Z" });
    expect(isFresh(old, NOW)).toBe(false);
    expect(isMoving(old, NOW)).toBe(false);
    expect(isMoving(vessel({ sog_kn: null }), NOW)).toBe(false);
    expect(isMoving(vessel({ sog_kn: 0.9 }), NOW)).toBe(false);
    expect(isFresh(vessel({ observed_at: "bad" }), NOW)).toBe(false);
  });

  it("classifies ITU type codes and keeps unreported ones apart", () => {
    expect([70, 89, 60, 30, 37, 52, 99, null].map((t) => vesselClass(t).id))
      .toEqual(["cargo", "tanker", "passenger", "fishing", "pleasure", "service", "other", "other"]);
  });

  it("points an arrow along the course and draws no arrow without a direction", () => {
    const [north, headingOnly, none] = vesselCollection(
      [vessel({ cog_deg: 0 }), vessel({ cog_deg: null }), vessel({ cog_deg: null, heading_deg: null })], { nowMs: NOW, selected: "338000001" },
    ).features.map((f) => f.properties);
    expect([north.direction, north.moving, north.selected]).toEqual([0, true, true]);
    expect([headingOnly.direction, headingOnly.moving]).toEqual([85, true]);
    expect(none.moving).toBe(false);
  });

  it("breaks the track line where the vessel was not heard", () => {
    const at = (lon, new_leg = false) => ({ lon, lat: 18, new_leg });
    const { features } = trackCollection([at(-66, true), at(-66.1), at(-67, true), at(-68, true), at(-68.1)]);
    expect(features.map((f) => f.geometry.type)).toEqual(["LineString", "Point", "LineString"]);
    expect(trackCollection([]).features).toEqual([]);
  });

  it("filters by text, type and activity", () => {
    const rows = [vessel(), vessel({ mmsi: "338000002", vessel_name: null, ship_type: 37, sog_kn: 0, destination: null })];
    const mmsis = (options) => filterVessels(rows, { nowMs: NOW, ...options }).map((r) => r.mmsi);
    expect(mmsis({})).toHaveLength(2);
    expect(mmsis({ query: " san j" })).toEqual(["338000001"]);
    expect(mmsis({ query: "0002" })).toEqual(["338000002"]);
    expect(mmsis({ classId: "pleasure" })).toEqual(["338000002"]);
    expect(mmsis({ activity: "moving" })).toEqual(["338000001"]);
    expect(summarize(rows, NOW)).toMatchObject({ total: 2, fresh: 2, moving: 1 });
  });

  it("formats absent values as absent, not zero", () => {
    expect([formatBearing(null), formatBearing(0), formatBearing(359.6)]).toEqual(["—", "000°", "000°"]);
    expect([formatAge(null), formatAge(0.2), formatAge(45), formatAge(180), formatAge(8800)]).toEqual(["unknown", "under 1 min", "45 min", "3 h", "6 days"]);
    expect([navStatusLabel(null), navStatusLabel(0), navStatusLabel(9)]).toEqual(["Not reported", "Under way using engine", "Status code 9"]);
    expect(vesselName(vessel({ vessel_name: null }))).toBe("MMSI 338000001");
  });
});
