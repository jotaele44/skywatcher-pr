import { describe, expect, it } from "vitest";
import {
  bucketState, carryForward, dayStart, frameIndexAt, frameToAircraft, shiftDate, zoneAbbreviation, zoneClock, zoneDate,
} from "./timelineModel";

const PR = "America/Puerto_Rico";

describe("local days", () => {
  it("start at local midnight, also across a clock change", () => {
    expect(new Date(dayStart("2026-11-03", PR)).toISOString()).toBe("2026-11-03T04:00:00.000Z");
    expect(new Date(dayStart("2026-03-08", "America/New_York")).toISOString()).toBe("2026-03-08T05:00:00.000Z");
    expect(new Date(dayStart("2026-03-09", "America/New_York")).toISOString()).toBe("2026-03-09T04:00:00.000Z");
    expect(new Date(dayStart("2026-07-01", "Asia/Kolkata")).toISOString()).toBe("2026-06-30T18:30:00.000Z");
    expect(dayStart("3 Nov", PR)).toBeNaN();
  });

  it("name dates and clocks in the chosen zone", () => {
    const ts = Date.parse("2026-11-03T02:30:05Z");
    expect(zoneDate(ts, PR)).toBe("2026-11-02");
    expect(zoneClock(ts, PR)).toBe("22:30:05");
    expect(zoneClock(dayStart("2026-11-03", PR), PR, false)).toBe("00:00");
    expect(zoneAbbreviation(ts, PR)).toBe("AST");
    expect(shiftDate("2026-03-01", -1)).toBe("2026-02-28");
  });
});

describe("the recording overview", () => {
  it("tells an empty sky from nobody recording", () => {
    const now = 10_000_000;
    const bucket = (over) => ({ t: 5000, positions: 0, recorded_s: 0, ...over });
    expect(bucketState(bucket({ positions: 4 }), 900, now)).toBe("recorded");
    expect(bucketState(bucket({ recorded_s: 900 }), 900, now)).toBe("empty");
    expect(bucketState(bucket({ recorded_s: 60 }), 900, now)).toBe("none");
    expect(bucketState(bucket({ t: 20_000 }), 900, now)).toBe("future");
    // The quarter hour in progress, recorded since it began.
    expect(bucketState(bucket({ t: 9900, recorded_s: 60 }), 900, now)).toBe("empty");
  });
});

describe("playback frames", () => {
  const fields = ["hex", "lat", "lon", "alt_baro", "t", "type_code", "track", "sources"];
  const row = (hex, t, alt = 9000) => [hex, 18, -66, alt, t, "B738", 90, ["adsbfi"]];

  it("keep an aircraft until its position no longer stands for it", () => {
    const frames = [
      { t: 100, aircraft: [row("aaaaaa", 100), row("bbbbbb", 60, "ground")] },
      { t: 150, aircraft: [] },
      { t: 200, aircraft: [row("cccccc", 199)] },
    ];
    const names = carryForward(frames, fields, { air: 90, ground: 960 }).map((f) => f.aircraft.map((r) => r[0][0]).join(""));
    expect(names).toEqual(["ab", "ab", "bc"]);
  });

  it("carry each position's own age, and leave unknown values out", () => {
    const [raw] = frameToAircraft({ t: 130, aircraft: [["aaaaaa", 18, -66, null, 100, null, null, ["adsbfi"]]] }, fields);
    expect(raw).toEqual({ hex: "aaaaaa", lat: 18, lon: -66, sources: ["adsbfi"], seen_pos: 30, type: undefined });
  });

  it("derive a heading where the history has none", () => {
    const lol = ["hex", "lat", "lon", "source_type"];
    const previous = new Map([["aaaaaa", { lat: 18, lon: -66 }]]);
    const [raw] = frameToAircraft({ t: 1, aircraft: [["aaaaaa", 18, -65.9, "mlat"]] }, lol, previous, "adsblol");
    expect(raw.track).toBeCloseTo(90, 0);
    expect(raw).toMatchObject({ type: "mlat", sources: ["adsblol"], seen_pos: 0 });
  });

  it("are found by time", () => {
    const frames = [{ t: 10 }, { t: 20 }, { t: 30 }];
    expect([5_000, 20_000, 29_999, 99_000].map((ts) => frameIndexAt(frames, ts))).toEqual([-1, 1, 1, 2]);
  });
});
