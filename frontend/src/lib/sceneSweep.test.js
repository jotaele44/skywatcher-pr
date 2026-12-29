import { describe, expect, it } from "vitest";
import { controlPoints, exportBundle, historyText, panelText, rankAcross, replayBundle, siteTitle, trackText, visibleFeatures } from "./sceneSweep";

const site = (id, salience) => ({ site_id: id, salience, feature_ids: ["F-001"], cues: [], flight_track: {} });
const item = (id, name, sites) => ({
  id,
  file: { name },
  response: { report: { sites }, export: { id }, saved_result: { schema_version: "v", frames: [id] } },
});

describe("sceneSweep helpers", () => {
  it("ranks sites across images and leaves out unscored ones", () => {
    const ranked = rankAcross([
      item(1, "b.png", [site("S-001", 4), site("S-002", 0)]),
      item(2, "a.png", [site("S-001", 7), site("S-002", 4)]),
      { id: 3, file: { name: "c.png" }, response: null },
    ]);
    expect(ranked.map((s) => [s.itemId, s.salience])).toEqual([[2, 7], [2, 4], [1, 4]]);
  });

  it("says when a nearby track was not counted", () => {
    expect(trackText({ relation: "CROSSES", counted: false })).toMatch(/adds nothing to the score/);
    expect(trackText({ relation: "CROSSES", counted: true })).not.toMatch(/adds nothing/);
    expect(trackText({ relation: "NOT_IN_FRAME", counted: false })).toBe("No flight track is drawn in this image.");
  });

  it("bundles only finished images, and keeps export and replay apart", () => {
    const items = [item(1, "a", []), { id: 2, file: { name: "b" }, response: null }];
    expect(exportBundle(items).images).toEqual([{ id: 1 }]);
    expect(replayBundle(items)).toEqual({ schema_version: "v", frames: [1] });
    expect(replayBundle([])).toBeNull();
  });

  it("formats panel and history text", () => {
    expect(panelText({ reading: { barometric_altitude_ft: "1,550", ground_speed_mph: "120", playback_time: "10:03 AM" } })).toBe("1,550 ft · 120 mph · 10:03 AM");
    expect(historyText({ status: "NO_REGISTRATION" })).toMatch(/No registration/);
  });

  it("reads two typed points, and nothing less", () => {
    const row = { x: "1", y: "2", place: "18.25, -66.5" };
    expect(controlPoints([row, { x: 3, y: 4, place: "18 -67" }])).toEqual([{ x: 1, y: 2, lat: 18.25, lon: -66.5 }, { x: 3, y: 4, lat: 18, lon: -67 }]);
    expect(controlPoints([row, { ...row, x: "" }])).toBeNull();
    expect(controlPoints([row, { ...row, place: "18.2" }])).toBeNull();
    expect(controlPoints([row])).toBeNull();
  });

  it("titles a site by a cued object and hides rejected features", () => {
    const features = [
      { feature_id: "F-001", label: "Lane", path_px: [[0, 0], [1, 1]], state: "MODEL_ONLY" },
      { feature_id: "F-002", label: "Tank", path_px: [], state: "REJECTED_BY_CHECK" },
    ];
    expect(siteTitle({ site_id: "S", feature_ids: ["F-001", "F-002"], cues: [{ feature_ids: ["F-002"] }] }, features)).toBe("Tank and 1 related");
    expect(visibleFeatures(features, false)).toHaveLength(1);
    expect(visibleFeatures(features, true)).toHaveLength(2);
  });
});
