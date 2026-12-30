// The /live view in the page address: camera, layers, filters and, in playback,
// the time. Opening the link shows the same view. It never carries home, "your
// position" or other personal settings.
import { NO_FILTERS, activeFilterCount, normalizeFilters } from "./filters.js";

const round = (value, digits) => Number(Number(value).toFixed(digits));

export function encodeView({ view, baseLayer, overlays = [], mode3d = false, filters = NO_FILTERS, replayTs = null }) {
  const params = new URLSearchParams();
  if (view) {
    params.set("at", [round(view.center[1], 4), round(view.center[0], 4), round(view.zoom, 2)].join(","));
    if (round(view.bearing || 0, 0)) params.set("turn", String(round(view.bearing, 0)));
    if (round(view.pitch || 0, 0)) params.set("tilt", String(round(view.pitch, 0)));
  }
  if (mode3d) params.set("3d", "1");
  if (baseLayer && baseLayer !== "custom_tiles") params.set("map", baseLayer);
  if (overlays.length) params.set("layers", overlays.join(","));
  if (activeFilterCount(filters)) {
    /** @type {Record<string, any>} */
    const changed = Object.fromEntries(Object.entries(filters).filter(([key, value]) => (
      Array.isArray(value) ? value.length : value !== NO_FILTERS[key]
    )));
    if (changed.area) changed.area = changed.area.map((p) => p.map((n) => round(n, 4)));
    params.set("filter", JSON.stringify(changed));
  }
  if (Number.isFinite(replayTs)) params.set("time", new Date(replayTs).toISOString().replace(/\.\d+Z$/, "Z"));
  return params.toString();
}

/** What a link asks for; parts it does not mention, or gets wrong, are absent. */
export function decodeView(search) {
  const params = new URLSearchParams(search);
  /** @type {{camera?: {center: number[], zoom: number, bearing: number, pitch: number}, mode3d?: boolean, baseLayer?: string, overlays?: string[], filters?: any, replayTs?: number}} */
  const out = {};
  const at = (params.get("at") || "").split(",").map(Number);
  if (at.length === 3 && at.every(Number.isFinite) && Math.abs(at[0]) <= 85 && Math.abs(at[1]) <= 180) {
    out.camera = {
      center: [at[1], at[0]],
      zoom: Math.min(22, Math.max(1, at[2])),
      bearing: Number(params.get("turn")) || 0,
      pitch: Math.min(75, Math.max(0, Number(params.get("tilt")) || 0)),
    };
    // A link describes the whole view, so what it leaves out is off.
    out.mode3d = params.get("3d") === "1";
    out.overlays = (params.get("layers") || "").split(",").filter(Boolean);
    out.filters = normalizeFilters({});
  }
  if (params.get("map")) out.baseLayer = params.get("map");
  if (params.has("filter")) {
    try {
      out.filters = normalizeFilters(JSON.parse(params.get("filter")) || {});
    } catch {
      // a damaged link still opens, without its filter
    }
  }
  const time = Date.parse(params.get("time") || "");
  if (Number.isFinite(time) && time > 0) out.replayTs = time;
  return out;
}
