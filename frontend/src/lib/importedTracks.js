// View helpers for imported track files (Flight Archive → Track files tab).
// The server parses and stores the files (server/backend/track_import_router.py);
// nothing here parses geometry.

export const TRACK_FILE_ACCEPT =
  ".csv,.kml,.kmz,.gpx,text/csv,application/vnd.google-earth.kml+xml,application/vnd.google-earth.kmz,application/gpx+xml";

const TRACK_EXTENSIONS = new Set(["csv", "kml", "kmz", "gpx"]);

export const TIME_BASIS = Object.freeze({
  timestamped: { label: "Timestamped track", tone: "ready" },
  partial: { label: "Partly timestamped", tone: "warn" },
  none: { label: "Untimed path", tone: "warn" },
});

export const CANDIDATE_BASIS_LABELS = Object.freeze({
  source_sha256: "Same file bytes (SHA-256)",
  source_filename: "Same file name",
  callsign_time_overlap: "Callsign and overlapping UTC time",
});

export const CANDIDATE_NOTE =
  "Candidate links compare this file with Flight Archive corpus records. They are not identity bindings; conflicting links name more than one logical flight.";

export const CRS_BASIS_LABELS = Object.freeze({
  format_spec: "WGS84 by format specification",
  assumed_decimal_degrees: "WGS84 decimal degrees assumed (CSV states no CRS)",
});

// Same rule as the server (fpim.track_files.track_file_format, Python's
// PurePosixPath.suffix): the extension follows the last dot of the basename,
// which must be neither its first nor its last character (".kml" and "kml."
// have no extension).
export function isTrackFileName(name) {
  const base = String(name || "").replace(/\\/g, "/").split("/").at(-1).toLowerCase();
  const dot = base.lastIndexOf(".");
  if (dot <= 0 || dot >= base.length - 1) return false;
  return TRACK_EXTENSIONS.has(base.slice(dot + 1));
}

export function bytesToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  const chunkSize = 0x8000;
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
  }
  return btoa(binary);
}

export function timeBasis(value) {
  return TIME_BASIS[value] || { label: String(value || "unknown"), tone: "muted" };
}

export function candidateTone(status) {
  if (status === "conflicting") return "warn";
  if (status === "candidate") return "info";
  return "muted";
}

export function trackMapHref(trackId) {
  return `/routes?imported_track=${encodeURIComponent(String(trackId))}`;
}

// A human sentence for a failed request from the federation client, which sets
// `status` and keeps the parsed JSON body in `data`.
export function describeImportError(error) {
  const status = error?.status;
  const detail = error?.data?.detail;
  if (status === 401 || status === 403) {
    return "Write access is required to import track files. Set the write token, or use the app from the local network.";
  }
  if (status === 413) return "The file is larger than the import limit and was not stored.";
  if (status === 422 && detail && typeof detail === "object") {
    const reason = detail.diagnostics?.reason ? ` (${detail.diagnostics.reason})` : "";
    return `Not stored: the file parsed as ${detail.status}${reason}. Nothing was written.`;
  }
  if (typeof detail === "string" && detail) return detail;
  if (error instanceof Error && error.message && error.message !== "[object Object]") return error.message;
  return "The request failed.";
}

// One line per file for the upload receipts.
export function receiptFor(fileName, body) {
  return {
    file: fileName,
    ok: true,
    importId: body.import_id,
    duplicate: Boolean(body.duplicate),
    text: `${body.duplicate ? "Already stored" : "Stored"} as import #${body.import_id}: ${body.track_count} track(s), ${body.point_count} point(s), ${body.candidate_count} corpus candidate(s) · ${body.manifestation} · SHA-256 ${body.source_sha256}`,
  };
}

export function rejectedReceipt(fileName, error) {
  return { file: fileName, ok: false, importId: null, duplicate: false, text: describeImportError(error) };
}
