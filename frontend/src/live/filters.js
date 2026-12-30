// Filters of the /live map. One pure function decides what is shown, and the
// map, the list, the counts and playback all use its answer.
import { callsignOf } from "./aircraftModel.js";

export const CATEGORIES = Object.freeze([
  { id: "airliner", label: "Airliner", shapes: ["airliner", "heavy"] },
  { id: "jet_small", label: "Small jet", shapes: ["jet_small"] },
  { id: "prop", label: "Propeller", shapes: ["prop"] },
  { id: "helicopter", label: "Helicopter", shapes: ["helicopter"] },
  { id: "other", label: "Glider, balloon, drone", shapes: ["glider", "balloon", "uav"] },
  { id: "ground", label: "Ground vehicle", shapes: ["ground"] },
  { id: "unknown", label: "Unknown", shapes: ["unknown"] },
]);

export const FEEDS = Object.freeze([
  { id: "adsbfi", label: "adsb.fi" },
  { id: "opensky", label: "OpenSky" },
  { id: "adsblol", label: "adsb.lol" },
  { id: "flyitalyadsb", label: "FlyItalyADSB" },
]);

export const POSITION_TYPES = Object.freeze([
  { id: "adsb", label: "ADS-B" },
  { id: "mlat", label: "MLAT" },
  { id: "tisb", label: "TIS-B" },
  { id: "other", label: "Other" },
]);

/** @typedef {{altMin: number|null, altMax: number|null, speedMin: number|null, speedMax: number|null, text: string, categories: string[], feeds: string[], positionTypes: string[], ground: string, military: string, area: number[][]|null}} Filters */

/** @type {Readonly<Filters>} */
export const NO_FILTERS = Object.freeze({
  altMin: null, altMax: null, speedMin: null, speedMax: null, text: "",
  categories: [], feeds: [], positionTypes: [], ground: "any", military: "any", area: null,
});

export const MAX_AREA_POINTS = 24;

const numberOrNull = (value) => {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 && n <= 100_000 ? n : null;
};
const subset = (value, known) => {
  const ids = new Set(known.map((entry) => entry.id));
  return Array.isArray(value) ? [...new Set(value.filter((id) => ids.has(id)))] : [];
};

/** @returns {Filters} */
export function normalizeFilters(value = {}) {
  const area = Array.isArray(value.area)
    ? value.area
      .map((p) => (Array.isArray(p) ? [Number(p[0]), Number(p[1])] : [NaN, NaN]))
      .filter(([lon, lat]) => Math.abs(lon) <= 180 && Math.abs(lat) <= 85)
      .slice(0, MAX_AREA_POINTS)
    : [];
  return {
    altMin: numberOrNull(value.altMin),
    altMax: numberOrNull(value.altMax),
    speedMin: numberOrNull(value.speedMin),
    speedMax: numberOrNull(value.speedMax),
    text: typeof value.text === "string" ? value.text.slice(0, 60) : "",
    categories: subset(value.categories, CATEGORIES),
    feeds: subset(value.feeds, FEEDS),
    positionTypes: subset(value.positionTypes, POSITION_TYPES),
    ground: ["air", "ground"].includes(value.ground) ? value.ground : "any",
    military: ["only", "hide"].includes(value.military) ? value.military : "any",
    area: area.length >= 3 ? area : null,
  };
}

export function activeFilterCount(filters) {
  return [
    filters.altMin !== null || filters.altMax !== null,
    filters.speedMin !== null || filters.speedMax !== null,
    Boolean(filters.text.trim()),
    filters.categories.length > 0,
    filters.feeds.length > 0,
    filters.positionTypes.length > 0,
    filters.ground !== "any",
    filters.military !== "any",
    Boolean(filters.area),
  ].filter(Boolean).length;
}

export function positionTypeOf(ac) {
  const type = String(ac.source_type || "").toLowerCase();
  if (type.startsWith("adsb") || type.startsWith("adsr")) return "adsb";
  if (type.startsWith("mlat")) return "mlat";
  if (type.startsWith("tisb")) return "tisb";
  return "other";
}

/** Whether [lon, lat] lies inside a closed polygon (even-odd rule). */
export function insideArea(lon, lat, area) {
  let inside = false;
  for (let i = 0, j = area.length - 1; i < area.length; j = i, i += 1) {
    const [xi, yi] = area[i];
    const [xj, yj] = area[j];
    if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

const between = (value, min, max) => (
  (min === null && max === null) || (typeof value === "number" && (min === null || value >= min) && (max === null || value <= max))
);

/** An aircraft that does not report a value fails a filter on that value. */
export function matchesFilters(ac, filters) {
  const altitude = ac.alt_baro === "ground" ? 0 : ac.alt_baro;
  if (!between(altitude, filters.altMin, filters.altMax)) return false;
  if (!between(ac.gs, filters.speedMin, filters.speedMax)) return false;
  if (filters.ground === "air" && ac.alt_baro === "ground") return false;
  if (filters.ground === "ground" && ac.alt_baro !== "ground") return false;
  if (filters.military === "only" && !ac.military) return false;
  if (filters.military === "hide" && ac.military) return false;
  if (filters.categories.length && !CATEGORIES.some((c) => filters.categories.includes(c.id) && c.shapes.includes(ac.shape))) return false;
  if (filters.feeds.length && !(ac.sources || []).some((name) => filters.feeds.includes(name))) return false;
  if (filters.positionTypes.length && !filters.positionTypes.includes(positionTypeOf(ac))) return false;
  if (filters.area && !insideArea(ac.lon, ac.lat, filters.area)) return false;
  const words = filters.text.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length) {
    const about = [callsignOf(ac), ac.registration, ac.type, ac.description, ac.operator, ac.hex].filter(Boolean).join(" ").toLowerCase();
    if (!words.every((word) => about.includes(word))) return false;
  }
  return true;
}

/**
 * Splits aircraft with a position into those to show and those the filters hide.
 * A selected aircraft always stays: hiding what someone is following would read
 * as "gone".
 */
export function applyFilters(aircraft, filters = NO_FILTERS, { selected = new Set(), isolate = false } = {}) {
  const shown = [];
  const hidden = [];
  for (const ac of aircraft) {
    if (ac.lat === null || ac.lon === null) continue;
    if (selected.has(ac.hex)) shown.push(ac);
    else if ((isolate && selected.size) || !matchesFilters(ac, filters)) hidden.push(ac);
    else shown.push(ac);
  }
  return { shown, hidden };
}
