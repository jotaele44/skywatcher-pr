// Plain words for the Sources panel (GET /api/console/live/sources).

export const SOURCE_STATES = Object.freeze({
  up: { label: "Receiving", tone: "text-emerald-300" },
  waiting: { label: "Paused", tone: "text-amber-300" },
  down: { label: "Not answering", tone: "text-red-300" },
  idle: { label: "Not asked yet", tone: "text-slate-400" },
});

export const ROLE_LABELS = Object.freeze({
  primary: "Main feed",
  secondary: "Second network",
  backup: "Backup",
  optional: "Optional",
});

export function formatInterval(seconds) {
  if (!Number.isFinite(seconds)) return "n/a";
  if (seconds < 90) return `${Math.round(seconds)} s`;
  const minutes = seconds / 60;
  return minutes < 90 ? `${Math.round(minutes)} min` : `${Math.round(minutes / 60)} h`;
}

export function formatAge(iso, nowMs = Date.now()) {
  const then = Date.parse(iso || "");
  if (!Number.isFinite(then)) return "never";
  return `${formatInterval(Math.max(0, (nowMs - then) / 1000))} ago`;
}

export function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return "none yet";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

export function allowanceText(allowance) {
  if (!allowance || !Number.isFinite(allowance.limit)) return null;
  const reset = allowance.resets_at_utc ? `, resets ${allowance.resets_at_utc.slice(11, 16)} UTC` : "";
  return `${allowance.remaining} of ${allowance.limit} left today${reset}`;
}

// Feeds behind the current answer, for the credit line: [{ label, url }].
export function creditsOf(source, mode, replaySource = null) {
  if (replaySource === "recording") return [{ label: "your recording (adsb.fi, OpenSky, adsb.lol)", url: "https://adsb.fi" }];
  if (mode === "replay" || !source?.feeds) {
    return [{ label: "adsb.lol contributors (ODbL 1.0)", url: "https://adsb.lol" }];
  }
  return source.feeds.map((feed) => ({ label: feed.attribution, url: feed.url }));
}
