import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import DirtPathTracer from "./DirtPathTracer";

const { traceDirtPaths } = vi.hoisted(() => ({ traceDirtPaths: vi.fn() }));
vi.mock("@/api/federationClient", () => ({ federation: { satim: { traceDirtPaths } } }));

const RESULT = {
  schema_version: "satim.paths.dirt_path_trace.v0.1",
  method_version: "satim.paths.dirt_path_tracer.v0.1.0",
  source: { sha256: "a".repeat(64), path: "scene.png" },
  image: { width_px: 400, height_px: 300, analysis_width_px: 400, analysis_height_px: 300, coordinate_system: "IMAGE_PIXEL_XY_ORIGIN_TOP_LEFT" },
  roi_px: null,
  terminal_state: "DIRT_PATH_CANDIDATES_TRACED",
  total_length_px: 420,
  paths: [
    {
      path_id: "DP-001", confidence: 0.86, polyline_px: [[10, 10], [200, 150]], inferred_spans_px: [[[50, 40], [70, 55]]],
      length_px: 240, mean_width_px: 6.2, observed_fraction: 0.9, sinuosity: 1.1,
      confidence_components: { length: 1, surface_contrast: 0.8 },
      corridor_signals: { UNPAVED_LINEAR_CLEARING: 0.86, CONTINUITY: 0.9 },
    },
    {
      path_id: "DP-002", confidence: 0.32, polyline_px: [[200, 150], [380, 280]], inferred_spans_px: [],
      length_px: 180, mean_width_px: 5, observed_fraction: 1, sinuosity: null,
      confidence_components: { length: 0.8 }, corridor_signals: {},
    },
  ],
  nodes: [
    { node_id: "N-001", kind: "TERMINUS", point_px: [10, 10], path_ids: ["DP-001"] },
    { node_id: "N-002", kind: "JUNCTION", point_px: [200, 150], path_ids: ["DP-001", "DP-002"] },
  ],
  review_required: true,
  limitations: ["Visible image-pixel geometry only."],
};

class LoadedImage {
  /** @type {null | (() => void)} */
  onload = null;
  constructor() {
    this.naturalWidth = 400;
    this.naturalHeight = 300;
  }
  set src(value) {
    this._src = value;
    setTimeout(() => this.onload?.(), 0);
  }
  get src() {
    return this._src;
  }
}

beforeEach(() => {
  vi.stubGlobal("Image", LoadedImage);
  URL.createObjectURL = vi.fn(() => "blob:scene");
  URL.revokeObjectURL = vi.fn();
  traceDirtPaths.mockResolvedValue(RESULT);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

const png = () => new File([new Uint8Array([137, 80, 78, 71])], "scene.png", { type: "image/png" });

async function upload() {
  render(<DirtPathTracer />);
  fireEvent.change(screen.getByLabelText("Image to trace"), { target: { files: [png()] } });
  await screen.findByRole("button", { name: /Trace paths/ });
}

describe("DirtPathTracer", () => {
  it("uploads an image, traces it, and draws and lists the paths", async () => {
    await upload();
    fireEvent.click(screen.getByRole("button", { name: /Trace paths/ }));
    const results = await screen.findByRole("region", { name: "Trace results" });

    const body = traceDirtPaths.mock.calls[0][0];
    expect(body.get("file").name).toBe("scene.png");
    expect(body.get("roi")).toBeNull();
    expect(within(results).getByText("2")).toBeTruthy();
    expect(within(results).getByText("Review required")).toBeTruthy();
    const overlay = screen.getByRole("img", { name: "Traced dirt paths" });
    expect(overlay.querySelectorAll("polyline")).toHaveLength(2);
    expect(overlay.querySelectorAll("line")).toHaveLength(1); // inferred span

    fireEvent.change(within(results).getByRole("slider"), { target: { value: "0.5" } });
    expect(overlay.querySelectorAll("polyline")).toHaveLength(1);
    expect(within(results).getByText("Showing 1 of 2")).toBeTruthy();

    fireEvent.click(within(results).getByRole("button", { name: "DP-001" }));
    const detail = screen.getByRole("region", { name: "Path detail" });
    expect(detail.textContent).toMatch("unpaved linear clearing");
  });

  it("sends a drawn region and marks the result stale when the region changes", async () => {
    await upload();
    fireEvent.click(screen.getByRole("button", { name: "Select region" }));
    const overlay = screen.getByRole("img", { name: "Traced dirt paths" });
    overlay.getBoundingClientRect = () => /** @type {DOMRect} */ (/** @type {unknown} */ ({ left: 0, top: 0, width: 400, height: 300 }));
    fireEvent.pointerDown(overlay, { clientX: 0, clientY: 100, pointerId: 1 });
    fireEvent.pointerMove(overlay, { clientX: 400, clientY: 300, pointerId: 1 });
    fireEvent.pointerUp(overlay, { pointerId: 1 });
    expect(screen.getByLabelText("Region").textContent).toMatch("region 0,100 → 400,300");

    fireEvent.click(screen.getByRole("button", { name: /Trace paths/ }));
    await screen.findByRole("region", { name: "Trace results" });
    expect(traceDirtPaths.mock.calls[0][0].get("roi")).toBe("0,100,400,300");

    fireEvent.click(screen.getByRole("button", { name: /Clear region/ }));
    expect(screen.getByText(/result below is for a different image or region/)).toBeTruthy();
    expect(overlay.querySelectorAll("polyline")).toHaveLength(0);
  });

  it("explains access, server and empty-result states", async () => {
    traceDirtPaths.mockRejectedValueOnce(Object.assign(new Error("Forbidden"), { status: 403 }));
    await upload();
    fireEvent.click(screen.getByRole("button", { name: /Trace paths/ }));
    expect((await screen.findByRole("alert")).textContent).toMatch("needs write access");

    traceDirtPaths.mockRejectedValueOnce(Object.assign(new Error("x"), { status: 415, data: { detail: "The file is not an image this tracer can read" } }));
    fireEvent.click(screen.getByRole("button", { name: /Trace paths/ }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch("not an image"));

    traceDirtPaths.mockResolvedValueOnce({ ...RESULT, paths: [], nodes: [], total_length_px: 0, terminal_state: "NO_DIRT_PATH_TRACED" });
    fireEvent.click(screen.getByRole("button", { name: /Trace paths/ }));
    expect(await screen.findByText(/No dirt path was traced/)).toBeTruthy();
  });

  it("rejects non-image files before uploading", async () => {
    render(<DirtPathTracer />);
    const text = new File(["hello"], "notes.txt", { type: "text/plain" });
    fireEvent.change(screen.getByLabelText("Image to trace"), { target: { files: [text] } });
    expect(screen.getByRole("alert").textContent).toMatch("Choose an image file");
    expect(traceDirtPaths).not.toHaveBeenCalled();
  });
});
