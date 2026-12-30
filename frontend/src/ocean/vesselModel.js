// Pure helpers for vessel position records (schemas/vessel_position.schema.json).

// The source calls a vessel under way when it was heard in the last 30 minutes;
// older positions in its answer are last known places of stationary vessels.
export const FRESH_MINUTES = 30;
export const MOVING_KNOTS = 1;

/** @type {ReadonlyArray<{id: string, label: string, color: string, test: (type: number) => boolean}>} */
export const VESSEL_CLASSES = Object.freeze([
  { id: "cargo", label: "Cargo", color: "#6ee7a0", test: (t) => t >= 70 && t <= 79 },
  { id: "tanker", label: "Tanker", color: "#ff8f70", test: (t) => t >= 80 && t <= 89 },
  { id: "passenger", label: "Passenger", color: "#7cb8ff", test: (t) => t >= 60 && t <= 69 },
  { id: "fishing", label: "Fishing", color: "#ffd166", test: (t) => t === 30 },
  { id: "pleasure", label: "Sailing and pleasure", color: "#d9a5ff", test: (t) => t === 36 || t === 37 },
  { id: "service", label: "Tug, pilot and public service", color: "#5ce1e6", test: (t) => [31, 32, 33, 34, 35].includes(t) || (t >= 50 && t <= 59) },
  { id: "other", label: "Other or not reported", color: "#cbd5e1", test: () => true },
]);

const OTHER = VESSEL_CLASSES[VESSEL_CLASSES.length - 1];

export function vesselClass(shipType) {
  return typeof shipType === "number" ? VESSEL_CLASSES.find((entry) => entry.test(shipType)) || OTHER : OTHER;
}

const NAV_STATUS = {
  0: "Under way using engine", 1: "At anchor", 2: "Not under command", 3: "Restricted manoeuvrability",
  4: "Constrained by draught", 5: "Moored", 6: "Aground", 7: "Engaged in fishing", 8: "Under way sailing",
  11: "Towing astern", 12: "Pushing ahead or towing alongside", 14: "Distress beacon active",
};

export function navStatusLabel(code) {
  if (code === null || code === undefined) return "Not reported";
  return NAV_STATUS[code] || `Status code ${code}`;
}

export function ageMinutes(vessel, nowMs) {
  const at = Date.parse(vessel.observed_at);
  return Number.isFinite(at) ? Math.max(0, (nowMs - at) / 60_000) : null;
}

export function isFresh(vessel, nowMs) {
  const age = ageMinutes(vessel, nowMs);
  return age !== null && age <= FRESH_MINUTES;
}

// Under way now: recently heard and making way. An old position with a speed is
// not evidence that the vessel is moving now.
export function isMoving(vessel, nowMs) {
  return isFresh(vessel, nowMs) && typeof vessel.sog_kn === "number" && vessel.sog_kn >= MOVING_KNOTS;
}

export function formatAge(minutes) {
  if (minutes === null) return "unknown";
  if (minutes < 1) return "under 1 min";
  if (minutes < 90) return `${Math.round(minutes)} min`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h`;
  return `${Math.round(minutes / 1440)} days`;
}

export function vesselName(vessel) {
  return vessel.vessel_name || `MMSI ${vessel.mmsi}`;
}

const numberText = (value, unit, digits = 0) => (typeof value === "number" ? `${value.toFixed(digits)} ${unit}` : "—");
export const formatSpeed = (value) => numberText(value, "kn", 1);
export const formatMetres = (value, digits = 0) => numberText(value, "m", digits);
export const formatBearing = (value) => (typeof value === "number" ? `${String(Math.round(value) % 360).padStart(3, "0")}°` : "—");

/**
 * @param {any[]} vessels
 * @param {{query?: string, classId?: string, activity?: string, nowMs: number}} options
 */
export function filterVessels(vessels, { query = "", classId = "all", activity = "all", nowMs }) {
  const text = query.trim().toLowerCase();
  return vessels.filter((vessel) => {
    if (classId !== "all" && vesselClass(vessel.ship_type).id !== classId) return false;
    if (activity === "moving" && !isMoving(vessel, nowMs)) return false;
    if (activity === "fresh" && !isFresh(vessel, nowMs)) return false;
    if (!text) return true;
    return [vessel.vessel_name, vessel.mmsi, vessel.call_sign, vessel.imo, vessel.destination]
      .some((value) => value !== null && value !== undefined && String(value).toLowerCase().includes(text));
  });
}

export function summarize(vessels, nowMs) {
  const byClass = new Map(VESSEL_CLASSES.map((entry) => [entry.id, 0]));
  let fresh = 0;
  let moving = 0;
  for (const vessel of vessels) {
    const { id } = vesselClass(vessel.ship_type);
    byClass.set(id, byClass.get(id) + 1);
    if (isFresh(vessel, nowMs)) fresh += 1;
    if (isMoving(vessel, nowMs)) moving += 1;
  }
  return { total: vessels.length, fresh, moving, byClass: VESSEL_CLASSES.map((entry) => ({ ...entry, count: byClass.get(entry.id) })) };
}

export function vesselCollection(vessels, { nowMs, selected = null }) {
  return {
    type: "FeatureCollection",
    features: vessels.map((vessel) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [vessel.lon, vessel.lat] },
      properties: {
        mmsi: vessel.mmsi,
        color: vesselClass(vessel.ship_type).color,
        // The arrow shows travel, so course comes before heading. A vessel with
        // neither is drawn as a dot rather than pointing north.
        direction: vessel.cog_deg ?? vessel.heading_deg ?? 0,
        moving: isMoving(vessel, nowMs) && (vessel.cog_deg ?? vessel.heading_deg) !== null,
        fresh: isFresh(vessel, nowMs),
        selected: vessel.mmsi === selected,
      },
    })),
  };
}

// One line per leg: a stretch in which the vessel was not heard is a gap, not a
// straight line across it.
export function trackCollection(points) {
  /** @type {number[][][]} */
  const legs = [];
  for (const point of points) {
    if (point.new_leg || !legs.length) legs.push([]);
    legs[legs.length - 1].push([point.lon, point.lat]);
  }
  return {
    type: "FeatureCollection",
    features: legs.map((leg) => ({
      type: "Feature",
      properties: {},
      geometry: leg.length > 1 ? { type: "LineString", coordinates: leg } : { type: "Point", coordinates: leg[0] },
    })),
  };
}
