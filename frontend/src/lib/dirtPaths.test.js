import { describe, expect, it, vi } from "vitest";
import {
  clientToImage,
  confidenceBand,
  drawOverlay,
  normalizeRect,
  pointsAttr,
  roiString,
  sameRoi,
  summarize,
  traceFileName,
  visibleNodes,
  visiblePaths,
} from "./dirtPaths";

const PATHS = [
  { path_id: "DP-001", confidence: 0.9, polyline_px: [[0, 0], [10, 5]], inferred_spans_px: [[[2, 1], [4, 2]]] },
  { path_id: "DP-002", confidence: 0.3, polyline_px: [[10, 5], [20, 9]], inferred_spans_px: [] },
];
const NODES = [
  { node_id: "N-001", kind: "TERMINUS", point_px: [0, 0], path_ids: ["DP-001"] },
  { node_id: "N-002", kind: "JUNCTION", point_px: [10, 5], path_ids: ["DP-001", "DP-002"] },
  { node_id: "N-003", kind: "TERMINUS", point_px: [20, 9], path_ids: ["DP-002"] },
];

describe("dirtPaths helpers", () => {
  it("formats polylines and bands", () => {
    expect(pointsAttr([[1, 2], [3.5, 4]])).toBe("1,2 3.5,4");
    expect(confidenceBand(0.7)).toBe("high");
    expect(confidenceBand(0.4)).toBe("medium");
    expect(confidenceBand(0.39)).toBe("low");
  });

  it("filters paths and drops nodes that only touch hidden paths", () => {
    const shown = visiblePaths(PATHS, 0.5);
    expect(shown.map((p) => p.path_id)).toEqual(["DP-001"]);
    const nodes = visibleNodes(NODES, shown);
    expect(nodes.map((n) => n.node_id)).toEqual(["N-001", "N-002"]);
    expect(nodes[1].kind).toBe("TERMINUS"); // its other path is hidden
    expect(visibleNodes(NODES, PATHS)[1].kind).toBe("JUNCTION");
  });

  it("normalizes drag rectangles in any direction and clamps them", () => {
    expect(normalizeRect({ x: 90.4, y: 80 }, { x: 10, y: -5 }, 100, 60)).toEqual([10, 0, 90, 60]);
    expect(normalizeRect({ x: 5, y: 5 }, { x: 8, y: 40 }, 100, 60)).toBeNull();
    expect(roiString([1, 2, 3, 4])).toBe("1,2,3,4");
    expect(roiString(null)).toBe("");
    expect(sameRoi(null, null)).toBe(true);
    expect(sameRoi([1, 2, 3, 4], [1, 2, 3, 4])).toBe(true);
    expect(sameRoi([1, 2, 3, 4], null)).toBe(false);
  });

  it("maps pointer coordinates to image pixels", () => {
    const rect = { left: 100, top: 50, width: 200, height: 100 };
    expect(clientToImage({ clientX: 200, clientY: 100 }, rect, 1000, 500)).toEqual({ x: 500, y: 250 });
  });

  it("summarizes a result and names exports after the source", () => {
    expect(summarize({ paths: PATHS, nodes: NODES, total_length_px: 41.6 })).toEqual({
      pathCount: 2,
      highCount: 1,
      junctionCount: 1,
      totalLength: 42,
    });
    expect(summarize(null).pathCount).toBe(0);
    expect(traceFileName("IMG 8705.png", "json")).toBe("IMG_8705.dirt-paths.json");
    expect(traceFileName("", "png")).toBe("image.dirt-paths.png");
  });

  it("draws paths, inferred spans and nodes onto a canvas context", () => {
    const ctx = {
      drawImage: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(),
      arc: vi.fn(), fill: vi.fn(), setLineDash: vi.fn(),
    };
    drawOverlay(ctx, { naturalWidth: 300, naturalHeight: 200 }, PATHS, NODES, { selectedId: "DP-002" });
    expect(ctx.drawImage).toHaveBeenCalledWith(expect.anything(), 0, 0, 300, 200);
    expect(ctx.stroke).toHaveBeenCalledTimes(2 + 1 + NODES.length);
    expect(ctx.arc).toHaveBeenCalledTimes(NODES.length);
  });
});
