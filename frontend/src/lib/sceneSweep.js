// Pure helpers for the Scene Sweep page.

export const STATE_META = {
  CHECK_SUPPORTS: { label: "Pixel check agrees", color: "#34d399" },
  MODEL_ONLY: { label: "Model only, no pixel test", color: "#38bdf8" },
  CHECK_DISAGREES: { label: "Pixel check disagrees", color: "#fbbf24" },
  REJECTED_BY_CHECK: { label: "Rejected by check", color: "#f87171" },
};

const CUES = {
  DISTINCT_STRUCTURE: "Distinct structure",
  UNCLASSIFIED_OBJECT: "Unclassified object",
  PAIRED_STRUCTURES: "Paired structures",
  MAINTAINED_CLEARING: "Cleared or maintained ground",
  ACCESS_SHARED_WITH_BUILDING: "Way in also reaches another building",
  ACCESS_PASSES_BUILDING: "Route goes past a building",
  SINGLE_VISIBLE_ACCESS: "Only one visible way in",
  UTILITY_LINE_CROSSES_CLEARING: "Utility line crosses it",
  ROOFTOP_SOLAR: "Rooftop solar",
  PIXEL_CHECK_SUPPORTS: "Pixel check agrees",
  FLIGHT_TRACK_NEAR: "Flight track crosses or is near",
};
export const cueLabel = (cue) => CUES[cue] ?? cue.replace(/_/g, " ").toLowerCase();

const TRACKS = {
  CROSSES: "The drawn track crosses this site in the image.",
  NEAR: "The drawn track is near this site in the image.",
  NOT_NEAR: "The drawn track is not near this site.",
  NOT_IN_FRAME: "No flight track is drawn in this image.",
};
export function trackText(track) {
  const base = TRACKS[track.relation] ?? track.relation;
  if (!["CROSSES", "NEAR"].includes(track.relation) || track.counted) return base;
  return `${base} It adds nothing to the score without at least two ground cues.`;
}

export function panelText(panel) {
  const reading = panel.reading ?? {};
  const parts = [
    reading.barometric_altitude_ft && `${reading.barometric_altitude_ft} ft`,
    reading.ground_speed_mph && `${reading.ground_speed_mph} mph`,
    [reading.playback_date, reading.playback_time].filter(Boolean).join(" "),
  ].filter(Boolean);
  return parts.join(" · ");
}

export function historyText(history) {
  switch (history.status) {
    case "LOGGED_CAPTURES":
      return `${history.registration}: ${history.captures} logged screenshots on ${history.days} days, ${history.first_date} to ${history.last_date}.`;
    case "NO_LOGGED_CAPTURES":
      return `${history.registration}: no logged screenshots.`;
    case "NO_HISTORY_SOURCE":
      return `${history.registration}: the capture log is not available.`;
    default:
      return "No registration was read or entered.";
  }
}

// Sites from every finished image, best first. Sites with no cue are left to the feature list.
export function rankAcross(items) {
  return items
    .flatMap((item) =>
      (item.response?.report.sites ?? [])
        .filter((site) => site.salience > 0)
        .map((site) => ({ ...site, itemId: item.id, fileName: item.file.name })),
    )
    .sort((a, b) => b.salience - a.salience || a.fileName.localeCompare(b.fileName));
}

export function siteTitle(site, features) {
  const names = site.feature_ids
    .map((id) => features.find((feature) => feature.feature_id === id))
    .filter(Boolean);
  const cued = new Set(site.cues.flatMap((cue) => cue.feature_ids));
  const lead = names.find((feature) => cued.has(feature.feature_id) && !feature.path_px.length) ?? names[0];
  if (!lead) return site.site_id;
  return names.length > 1 ? `${lead.label} and ${names.length - 1} related` : lead.label;
}

export function visibleFeatures(features, showRejected) {
  return features.filter((feature) => showRejected || feature.state !== "REJECTED_BY_CHECK");
}

export function exportBundle(items) {
  return {
    schema_version: "corrim.scene_context.export_bundle.v0.1",
    images: items.filter((item) => item.response).map((item) => item.response.export),
  };
}

export function replayBundle(items) {
  const done = items.filter((item) => item.response).map((item) => item.response.saved_result);
  return done.length ? { schema_version: done[0].schema_version, frames: done.flatMap((saved) => saved.frames) } : null;
}

export function utilityText(infrastructure) {
  return `${infrastructure.status.replace(/_/g, " ").toLowerCase()}: ${infrastructure.detail}`;
}

// Two typed rows ({ x, y, place: "latitude, longitude" }) as request points, or null while incomplete.
export function controlPoints(rows) {
  const points = rows.map((row) => {
    const place = /^\s*(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)\s*$/.exec(row.place);
    if (!place || row.x === "" || row.y === "") return null;
    return { x: Number(row.x), y: Number(row.y), lat: Number(place[1]), lon: Number(place[2]) };
  });
  return points.length === 2 && points.every(Boolean) ? points : null;
}
