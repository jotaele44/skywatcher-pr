import { describe, expect, it } from "vitest";
import {
  bytesToBase64,
  candidateTone,
  describeImportError,
  isTrackFileName,
  receiptFor,
  rejectedReceipt,
  timeBasis,
  trackMapHref,
} from "./importedTracks";

function failure(status, data) {
  const error = new Error(typeof data?.detail === "string" ? data.detail : "[object Object]");
  error.status = status;
  error.data = data;
  return error;
}

describe("importedTracks helpers", () => {
  it("accepts only the four track file types, case-insensitively", () => {
    expect(["a.csv", "B.KML", "c.kmz", "d.gpx", "dir/e.kml", "C:\\f.gpx"].every(isTrackFileName)).toBe(true);
    expect(["a.png", "kml", ".kml", "a.", "", null, "a.kml.zip"].some(isTrackFileName)).toBe(false);
  });

  it("base64-encodes exact bytes, including large buffers", () => {
    expect(bytesToBase64(new Uint8Array([0, 255, 10, 13]).buffer)).toBe("AP8KDQ==");
    const big = new Uint8Array(0x8000 * 2 + 7).map((_, i) => i % 256);
    expect(atob(bytesToBase64(big.buffer)).length).toBe(big.length);
  });

  it("labels time basis and candidate tones without inventing states", () => {
    expect(timeBasis("timestamped")).toEqual({ label: "Timestamped track", tone: "ready" });
    expect(timeBasis("none").label).toBe("Untimed path");
    expect(timeBasis("other")).toEqual({ label: "other", tone: "muted" });
    expect(candidateTone("conflicting")).toBe("warn");
    expect(candidateTone("candidate")).toBe("info");
    expect(candidateTone("none")).toBe("muted");
  });

  it("links a track to the shared map", () => {
    expect(trackMapHref(42)).toBe("/routes?imported_track=42");
  });

  it("explains each refusal the API can give", () => {
    expect(describeImportError(failure(401, { detail: "Missing or invalid write token" }))).toMatch(/Write access is required/);
    expect(describeImportError(failure(403, { detail: "public" }))).toMatch(/Write access is required/);
    expect(describeImportError(failure(413, { detail: "too big" }))).toMatch(/larger than the import limit/);
    expect(
      describeImportError(failure(422, { detail: { status: "MALFORMED_XML", diagnostics: { reason: "doctype_or_entity_declaration" } } })),
    ).toBe("Not stored: the file parsed as MALFORMED_XML (doctype_or_entity_declaration). Nothing was written.");
    expect(describeImportError(failure(400, { detail: "invalid source_bytes_base64" }))).toBe("invalid source_bytes_base64");
    expect(describeImportError(new Error("Network down"))).toBe("Network down");
  });

  it("writes receipts for stored, duplicate and refused files", () => {
    const body = {
      import_id: 3, track_count: 1, point_count: 3, candidate_count: 0,
      manifestation: "KML_GX_TRACK", source_sha256: "ab", duplicate: false,
    };
    expect(receiptFor("a.kml", body)).toMatchObject({ ok: true, importId: 3, duplicate: false });
    expect(receiptFor("a.kml", body).text).toMatch(/^Stored as import #3: 1 track\(s\), 3 point\(s\)/);
    expect(receiptFor("a.kml", { ...body, duplicate: true }).text).toMatch(/^Already stored as import #3/);
    expect(rejectedReceipt("b.kml", failure(413, {}))).toMatchObject({ ok: false, importId: null });
  });
});
