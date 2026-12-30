import { describe, expect, it } from "vitest";
import { addDays, isImporting, planImport } from "./useOceanHistory";

const published = { "2025-12-31": 200, "2026-01-01": 300, "2026-01-03": 100 };

describe("planImport", () => {
  it("adds up the download across a year change", () => {
    expect(planImport(published, "2025-12-31", "2026-01-01", 31)).toEqual({ days: 2, bytes: 500, missing: 0, problem: null });
  });

  it("says which ranges cannot be imported", () => {
    const problem = (start, end, max = 31) => planImport(published, start, end, max).problem;
    expect(problem("2025-12-31", "2026-01-03")).toBe("NOAA has not published 1 of these 4 days.");
    expect(problem("2026-02-01", "2026-02-02")).toBe("NOAA has not published these days.");
    expect(problem("2026-01-03", "2026-01-01")).toMatch(/before the first/);
    expect(problem("2025-12-31", "2026-01-01", 1)).toBe("At most 1 days can be imported at once.");
    expect(problem("", "2026-01-01")).toMatch(/Choose/);
  });
});

it("counts days in UTC and knows when an import is unfinished", () => {
  expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
  expect(isImporting(null)).toBe(false);
  expect(isImporting({ imports: [{ status: "FAILED" }] })).toBe(false);
  expect(isImporting({ imports: [{ status: "FAILED" }, { status: "QUEUED" }] })).toBe(true);
});
