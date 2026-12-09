// Pure helpers for the SATIM Dirt-Path Tracer page (src/pages/DirtPathTracer.jsx).
// Coordinates are source-image pixels, origin top-left, as the API returns them.

export const OBSERVED_COLOR = "#e62814";
export const INFERRED_COLOR = "#ffc800";
export const SELECTED_COLOR = "#38bdf8";

export function pointsAttr(polyline = []) {
  return polyline.map(([x, y]) => `${x},${y}`).join(" ");
}

export function confidenceBand(confidence) {
  if (confidence >= 0.7) return "high";
  if (confidence >= 0.4) return "medium";
  return "low";
}

export function visiblePaths(paths = [], minConfidence = 0) {
  return paths.filter((path) => path.confidence >= minConfidence);
}

// Nodes that touch at least one visible path; junction membership is narrowed
// to visible paths so a hidden path does not leave a dangling junction marker.
export function visibleNodes(nodes = [], paths = []) {
  const ids = new Set(paths.map((path) => path.path_id));
  return nodes
    .map((node) => ({ ...node, path_ids: node.path_ids.filter((id) => ids.has(id)) }))
    .filter((node) => node.path_ids.length > 0)
    .map((node) => (node.kind === "JUNCTION" && node.path_ids.length < 2 ? { ...node, kind: "TERMINUS" } : node));
}

// Rectangle from two drag corners, clamped to the image and rounded to whole
// pixels. Returns null when the drag is too small to be a deliberate region.
export function normalizeRect(a, b, width, height, minSize = 8) {
  const clampX = (value) => Math.max(0, Math.min(width, Math.round(value)));
  const clampY = (value) => Math.max(0, Math.min(height, Math.round(value)));
  const x0 = clampX(Math.min(a.x, b.x));
  const x1 = clampX(Math.max(a.x, b.x));
  const y0 = clampY(Math.min(a.y, b.y));
  const y1 = clampY(Math.max(a.y, b.y));
  if (x1 - x0 < minSize || y1 - y0 < minSize) return null;
  return [x0, y0, x1, y1];
}

export function roiString(roi) {
  return roi ? roi.join(",") : "";
}

export function sameRoi(a, b) {
  if (!a || !b) return !a && !b;
  return a.every((value, index) => value === b[index]);
}

// Client (pointer) coordinates to image pixels for an element that displays
// the whole image stretched to its bounding box.
export function clientToImage(event, rect, width, height) {
  return {
    x: ((event.clientX - rect.left) / rect.width) * width,
    y: ((event.clientY - rect.top) / rect.height) * height,
  };
}

export function formatPercent(value) {
  return `${Math.round(value * 100)}%`;
}

export function summarize(result) {
  const paths = result?.paths ?? [];
  const nodes = result?.nodes ?? [];
  return {
    pathCount: paths.length,
    highCount: paths.filter((path) => confidenceBand(path.confidence) === "high").length,
    junctionCount: nodes.filter((node) => node.kind === "JUNCTION").length,
    totalLength: Math.round(result?.total_length_px ?? 0),
  };
}

export function traceFileName(sourceName, suffix) {
  const stem = String(sourceName || "image").replace(/\.[^.]+$/, "").replace(/[^\w.-]+/g, "_") || "image";
  return `${stem}.dirt-paths.${suffix}`;
}

// Draw the traced paths onto a canvas holding the source image, for export.
export function drawOverlay(context, image, paths, nodes, { selectedId = null } = {}) {
  const width = image.naturalWidth || image.width;
  const height = image.naturalHeight || image.height;
  context.drawImage(image, 0, 0, width, height);
  const lineWidth = Math.max(3, Math.round(Math.max(width, height) / 300));
  context.lineJoin = "round";
  context.lineCap = "round";
  for (const path of paths) {
    context.strokeStyle = path.path_id === selectedId ? SELECTED_COLOR : OBSERVED_COLOR;
    context.lineWidth = lineWidth;
    context.setLineDash([]);
    context.beginPath();
    path.polyline_px.forEach(([x, y], index) => (index ? context.lineTo(x, y) : context.moveTo(x, y)));
    context.stroke();
    context.strokeStyle = INFERRED_COLOR;
    context.setLineDash([lineWidth * 2, lineWidth * 1.5]);
    for (const [[ax, ay], [bx, by]] of path.inferred_spans_px) {
      context.beginPath();
      context.moveTo(ax, ay);
      context.lineTo(bx, by);
      context.stroke();
    }
  }
  context.setLineDash([]);
  for (const node of nodes) {
    const [x, y] = node.point_px;
    context.beginPath();
    context.arc(x, y, lineWidth * 1.5, 0, Math.PI * 2);
    context.fillStyle = node.kind === "JUNCTION" ? "#ffffff" : OBSERVED_COLOR;
    context.fill();
    context.lineWidth = 1;
    context.strokeStyle = "#000000";
    context.stroke();
  }
}
