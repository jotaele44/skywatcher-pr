import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import SceneSweep from "./SceneSweep";

const { sceneSweepStatus, sweepScene } = vi.hoisted(() => ({ sceneSweepStatus: vi.fn(), sweepScene: vi.fn() }));
vi.mock("@/api/federationClient", () => ({ federation: { satim: { sceneSweepStatus, sweepScene } } }));

const feature = (id, label, state, extra = {}) => ({
  feature_id: id, label, state, element_id: "VAE-INF-009", element_name: "Water storage tank (municipal)",
  box_px: [10, 60, 40, 90], path_px: [], partly_hidden: false, clarity: "HIGH", setting: "NON_RESIDENTIAL",
  visible_evidence: ["Circular outline"], ordinary_explanations: ["Municipal water tank"], ruled_out: [],
  never_implies: ["facility purpose"], infrastructure: { status: "NO_COVERAGE", detail: "No tank records." },
  checks: [{ check: "circle", status: "PASSED", detail: "A circular edge." }], ...extra,
});
const RESPONSE = {
  replayed: false,
  export: { redacted: true },
  saved_result: { schema_version: "v", frames: [{}] },
  report: {
    screen: { width_px: 100, height_px: 200, viewport_px: [0, 10, 100, 150] },
    map_position: { status: "NOT_SET" },
    panel: { reading: { barometric_altitude_ft: "1,550" }, applies_to_visible_ground: false, reason: "The aircraft icon is not confirmed in the visible map area." },
    sites: [{ site_id: "S-001", salience: 4, feature_ids: ["F-001", "F-002"], cues: [{ cue: "PAIRED_STRUCTURES", weight: 1, feature_ids: ["F-001"] }], flight_track: { relation: "CROSSES", counted: false } }],
    features: [feature("F-001", "West tank", "CHECK_SUPPORTS"), feature("F-002", "Lane", "MODEL_ONLY", { path_px: [[1, 20], [50, 60]] }), feature("F-003", "Map pin", "REJECTED_BY_CHECK")],
    relations: [{ relation: "PAIRED_STRUCTURES", subject: "F-001", object: "F-002", detail: "Adjacent." }],
    aircraft_history: { status: "LOGGED_CAPTURES", registration: "N1", captures: 3, days: 2, first_date: "2025-08-16", last_date: "2025-09-01", note: "Not flights." },
    track_note: "Not a measured overflight.", limitations: ["Needs review."], runner: { model: "m", usage: { input_tokens: 5, output_tokens: 2 } }, versions: { sweep: "v0" },
  },
};
const ready = (available) => ({ model: { available, missing: available ? [] : ["ANTHROPIC_API_KEY"], production: false } });
const png = (name) => new File([new Uint8Array([1])], name, { type: "image/png" });
const add = (...names) => fireEvent.change(screen.getByLabelText("Images to sweep"), { target: { files: names.map(png) } });

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => "blob:x");
  URL.revokeObjectURL = vi.fn();
  sceneSweepStatus.mockResolvedValue(ready(true));
  sweepScene.mockResolvedValue(RESPONSE);
});
afterEach(() => vi.resetAllMocks());

describe("SceneSweep", () => {
  it("warns that images leave the machine, sweeps each one, and opens a ranked site", async () => {
    render(<SceneSweep />);
    expect((await screen.findByTestId("sweep-mode")).textContent).toMatch(/sent to the configured AI model provider/);
    add("a.png", "b.png");
    fireEvent.click(screen.getByRole("button", { name: "Sweep 2 images" }));
    const sites = await screen.findByRole("region", { name: "Sites to review" });
    await waitFor(() => expect(sweepScene).toHaveBeenCalledTimes(2));
    expect(sweepScene.mock.calls[0][0].get("result")).toBeNull();
    fireEvent.click(within(sites).getAllByRole("button", { name: /West tank and 1 related/ })[0]);

    const detail = screen.getByRole("region", { name: "Feature detail" });
    expect(detail.textContent).toMatch(/Municipal water tank/);
    expect(detail.textContent).toMatch(/no coverage: No tank records/);
    const context = screen.getByRole("group", { name: "Flight context" });
    expect(context.textContent).toMatch(/1,550 ft.*not confirmed/);
    expect(context.textContent).toMatch(/3 logged screenshots on 2 days/);
    const overlay = screen.getByRole("img", { name: "Features found in the image" });
    expect(overlay.querySelectorAll("g")).toHaveLength(2);
    fireEvent.click(screen.getByLabelText(/Show rejected \(1\)/));
    expect(overlay.querySelectorAll("g")).toHaveLength(3);
  });

  it("without a model it needs a saved result, which it then sends", async () => {
    sceneSweepStatus.mockResolvedValue(ready(false));
    render(<SceneSweep />);
    expect((await screen.findByTestId("sweep-mode")).textContent).toMatch(/No vision model is configured.*ANTHROPIC_API_KEY/);
    add("a.png");
    const run = screen.getByRole("button", { name: "Sweep 1 image" });
    expect(run).toHaveProperty("disabled", true);
    fireEvent.change(screen.getByLabelText("Saved sweep result"), { target: { files: [new File(["{}"], "r.json", { type: "application/json" })] } });
    expect(screen.getByTestId("sweep-mode").textContent).toMatch(/Nothing is sent/);
    fireEvent.click(run);
    await screen.findByRole("region", { name: "Sites to review" });
    expect(sweepScene.mock.calls[0][0].get("result").name).toBe("r.json");
  });

  it("keeps going after one failure and can retry it", async () => {
    sweepScene.mockRejectedValueOnce({ data: { detail: "The model returned no usable answer (refusal)." } });
    render(<SceneSweep />);
    await screen.findByTestId("sweep-mode");
    add("a.png", "b.png");
    fireEvent.click(screen.getByRole("button", { name: "Sweep 2 images" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/refusal/);
    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(sweepScene).toHaveBeenCalledTimes(3);
  });

  it("positions an image from two points by replaying its own result", async () => {
    render(<SceneSweep />);
    await screen.findByTestId("sweep-mode");
    add("a.png");
    fireEvent.click(screen.getByRole("button", { name: "Sweep 1 image" }));
    const panel = await screen.findByRole("group", { name: "Map position" });
    const apply = within(panel).getByRole("button", { name: "Apply position" });
    const type = (label, value) => fireEvent.change(within(panel).getByLabelText(label), { target: { value } });
    type("Point 1 x pixel", "10");
    type("Point 1 y pixel", "20");
    type("Point 1 coordinates", "18.1, -66.2");
    expect(apply).toHaveProperty("disabled", true);
    type("Point 2 x pixel", "90");
    type("Point 2 y pixel", "140");
    type("Point 2 coordinates", "18.0, -66.1");

    sweepScene.mockRejectedValueOnce({ data: { detail: "The two points do not fit a north-up map." } });
    fireEvent.click(apply);
    expect((await within(panel).findByRole("alert")).textContent).toMatch(/north-up/);

    const report = {
      ...RESPONSE.report,
      map_position: { status: "SET_FROM_TWO_POINTS", metres_per_px: 0.5, point_error_m: 2 },
      features: [feature("F-001", "West tank", "CHECK_SUPPORTS", { infrastructure: { status: "MATCH", detail: "2 records of this kind within 250 m." } })],
    };
    sweepScene.mockResolvedValueOnce({ ...RESPONSE, report });
    fireEvent.click(apply);
    expect((await within(panel).findByRole("list", { name: "Utility record results" })).textContent).toMatch(/West tank: match: 2 records/);
    const body = sweepScene.mock.calls.at(-1)[0];
    expect(body.get("result")).not.toBeNull(); // a replay, so no model is called
    expect(JSON.parse(body.get("control_points"))[1]).toEqual({ x: 90, y: 140, lat: 18, lon: -66.1 });

    fireEvent.click(within(panel).getByRole("button", { name: "Remove position" }));
    await waitFor(() => expect(within(panel).getByLabelText("Point 1 x pixel")).toHaveProperty("value", ""));
    expect(sweepScene.mock.calls.at(-1)[0].get("control_points")).toBeNull();
  });

  it("skips files that are not images", async () => {
    render(<SceneSweep />);
    await screen.findByTestId("sweep-mode");
    fireEvent.change(screen.getByLabelText("Images to sweep"), { target: { files: [new File(["x"], "a.txt", { type: "text/plain" })] } });
    expect(screen.getByRole("status").textContent).toMatch(/1 file\(s\) skipped/);
  });
});
