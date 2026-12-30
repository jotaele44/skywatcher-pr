// Time arithmetic for the /live timeline and playback. Pure functions.
export const MINUTE_MS = 60_000;
export const DAY_MS = 24 * 60 * MINUTE_MS;
export const SPEEDS = Object.freeze([1, 5, 10, 30, 60, 120, 300]);
export const DEFAULT_SPEED = 30;

/** Local calendar date ("2026-11-03") of an instant in a time zone. */
export function zoneDate(ts, timeZone) {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(new Date(ts));
  const get = (type) => parts.find((p) => p.type === type)?.value;
  return `${get("year")}-${get("month")}-${get("day")}`;
}

export function zoneClock(ts, timeZone, seconds = true) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone, hour: "2-digit", minute: "2-digit", ...(seconds ? { second: "2-digit" } : {}), hourCycle: "h23",
  }).format(new Date(ts));
}

export const utcClock = (ts) => new Date(ts).toISOString().slice(11, 19);

export function zoneAbbreviation(ts, timeZone) {
  const part = new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "short" })
    .formatToParts(new Date(ts)).find((p) => p.type === "timeZoneName");
  return part?.value || "local";
}

/** The instant a local calendar day begins, or NaN for text that is no date. */
export function dayStart(dateText, timeZone) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(dateText || ""))) return NaN;
  const midnightUtc = Date.parse(`${dateText}T00:00:00Z`);
  if (!Number.isFinite(midnightUtc)) return NaN;
  const offsetAt = (ts) => {
    const wall = Date.parse(`${zoneDate(ts, timeZone)}T${zoneClock(ts, timeZone)}Z`);
    return wall - Math.floor(ts / 1000) * 1000;
  };
  // Twice, because the offset at the first guess can differ across a clock change.
  const guess = midnightUtc - offsetAt(midnightUtc);
  return midnightUtc - offsetAt(guess);
}

export function shiftDate(dateText, days) {
  return new Date(Date.parse(`${dateText}T12:00:00Z`) + days * DAY_MS).toISOString().slice(0, 10);
}

/** What one quarter hour of the timeline shows. */
export function bucketState(bucket, bucketS, nowMs) {
  if (bucket.t * 1000 > nowMs) return "future";
  if (bucket.positions > 0) return "recorded";
  const elapsed = Math.min(bucketS, nowMs / 1000 - bucket.t);
  // Being recorded for most of it and seeing nothing is an answer too.
  return bucket.recorded_s >= elapsed * 0.5 && bucket.recorded_s > 0 ? "empty" : "none";
}

/**
 * Recorded frames only list new positions. Repeat each aircraft in the frames
 * after it for as long as its position stands for it, so that every frame is the
 * whole picture, as adsb.lol's are.
 */
export function carryForward(frames, fields, validS) {
  const hex = fields.indexOf("hex");
  const t = fields.indexOf("t");
  const alt = fields.indexOf("alt_baro");
  const present = new Map();
  return frames.map((frame) => {
    for (const row of frame.aircraft) present.set(row[hex], row);
    for (const [key, row] of present) {
      if (frame.t - row[t] > (row[alt] === "ground" ? validS.ground : validS.air)) present.delete(key);
    }
    return { ...frame, aircraft: [...present.values()] };
  });
}

/** Index of the last frame at or before an instant, or -1. */
export function frameIndexAt(frames, tsMs) {
  let best = -1;
  for (let lo = 0, hi = frames.length - 1; lo <= hi;) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].t * 1000 <= tsMs) { best = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return best;
}

// adsb.lol frames carry no heading; it follows from the previous position.
function headingBetween(from, lat, lon) {
  const rad = Math.PI / 180;
  const dLon = (lon - from.lon) * rad;
  const y = Math.sin(dLon) * Math.cos(lat * rad);
  const x = Math.cos(from.lat * rad) * Math.sin(lat * rad) - Math.sin(from.lat * rad) * Math.cos(lat * rad) * Math.cos(dLon);
  return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
}

/** Playback rows to the raw records normalizeAircraft() takes. */
export function frameToAircraft(frame, fields, previous = new Map(), feed = null) {
  return frame.aircraft.map((row) => {
    // Unknown values are left out, so they cannot erase what is already known.
    const raw = Object.fromEntries(fields.map((name, i) => [name, row[i]]).filter(([, value]) => value !== null && value !== undefined));
    const { source_type: type, type_code: t, t: seenAt, ...rest } = raw;
    const from = previous.get(raw.hex);
    const track = raw.track
      ?? (from && (from.lat !== raw.lat || from.lon !== raw.lon) ? headingBetween(from, raw.lat, raw.lon) : from?.track ?? undefined);
    return {
      ...rest, type, ...(track === undefined ? {} : { track }), ...(t ? { t } : {}),
      sources: raw.sources || (feed ? [feed] : []),
      seen_pos: seenAt === undefined ? 0 : Math.max(0, frame.t - seenAt),
    };
  });
}
