import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { axe } from "vitest-axe";
import ImportedTracksPanel from "./ImportedTracksPanel";

const api = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  importFile: vi.fn(),
  refreshCandidates: vi.fn(),
  geojsonUrl: (id) => `/api/tracks/imported/${id}.geojson`,
  sourceUrl: (id) => `/api/tracks/imported/${id}/source`,
}));
vi.mock("@/api/federationClient", () => ({ federation: { importedTracks: api } }));

const LISTED = {
  import_id: 7, source_filename: "n1.kml", format: "kml", track_count: 1, point_count: 3,
  candidate_count: 2, conflicting_count: 2,
};
const DETAIL = {
  import: {
    import_id: 7, source_filename: "n1.kml", source_sha256: "c".repeat(64), source_size_bytes: 512,
    format: "kml", manifestation: "KML_GX_TRACK", parser_version: "fpim-track-files/1",
    crs: "EPSG:4326", crs_basis: "format_spec", ingested_at: "2026-12-22T00:00:00Z",
    diagnostics: { accepted_points: 3 },
  },
  tracks: [{
    track_id: 11, track_index: 0, label_raw: "trail", callsign_raw: "TEST1", registration_raw: null,
    icao24_raw: null, aircraft_type_raw: null, identity_status: "SOURCE_IDENTITY_PRESENT",
    time_basis: "timestamped", point_count: 3, first_time_utc: "2026-01-01T00:00:00.000Z",
    last_time_utc: "2026-01-01T00:02:00.000Z", candidate_status: "conflicting",
    candidates: [
      { candidate_id: 1, corpus_uid: "mfl:a", snapshot_id: 1, basis: "callsign_time_overlap", binding_status: "conflicting" },
      { candidate_id: 2, corpus_uid: "mfl:b", snapshot_id: 1, basis: "callsign_time_overlap", binding_status: "conflicting" },
    ],
  }],
};

function apiError(status, detail) {
  const error = new Error(typeof detail === "string" ? detail : "[object Object]");
  error.status = status;
  error.data = { detail };
  return error;
}

const kml = (name = "n1.kml") => {
  const file = new File(["<kml/>"], name, { type: "application/vnd.google-earth.kml+xml" });
  // jsdom's File lacks arrayBuffer() on some versions.
  file.arrayBuffer = async () => new TextEncoder().encode("<kml/>").buffer;
  return file;
};

function renderPanel() {
  return render(
    <MemoryRouter>
      <ImportedTracksPanel />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.list.mockResolvedValue([]);
  api.get.mockResolvedValue(DETAIL);
});
afterEach(() => vi.clearAllMocks());

describe("ImportedTracksPanel", () => {
  it("shows the empty state and keeps recompute disabled", async () => {
    renderPanel();
    expect(await screen.findByText("No track files imported yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Recompute candidates/ })).toBeDisabled();
  });

  it("shows a load failure with a working retry", async () => {
    api.list.mockRejectedValueOnce(new Error("Network down")).mockResolvedValueOnce([LISTED]);
    renderPanel();
    expect(await screen.findByRole("alert")).toHaveTextContent("Network down");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("n1.kml")).toBeInTheDocument();
  });

  it("uploads a file, reports the receipt and opens the stored import", async () => {
    api.list.mockResolvedValueOnce([]).mockResolvedValue([LISTED]);
    api.importFile.mockResolvedValue({
      import_id: 7, source_sha256: "c".repeat(64), track_count: 1, point_count: 3, candidate_count: 2,
      duplicate: false, status: "READY", format: "kml", manifestation: "KML_GX_TRACK",
    });
    const { container } = renderPanel();
    await screen.findByText("No track files imported yet.");
    fireEvent.change(screen.getByLabelText("Import track files (CSV, KML, KMZ or GPX)"), { target: { files: [kml()] } });

    const receipts = await screen.findByRole("list", { name: "Import receipts" });
    expect(receipts).toHaveTextContent("Stored as import #7: 1 track(s), 3 point(s), 2 corpus candidate(s)");
    expect(api.importFile).toHaveBeenCalledWith({ source_bytes_base64: btoa("<kml/>"), source_filename: "n1.kml" });

    await screen.findByText("Import #7: n1.kml");
    const provenance = screen.getByLabelText("Import provenance");
    expect(provenance).toHaveTextContent("c".repeat(64));
    expect(provenance).toHaveTextContent("WGS84 by format specification");
    const table = screen.getByRole("table", { name: "Tracks in import #7" });
    expect(within(table).getByText("Timestamped track")).toBeInTheDocument();
    expect(within(table).getByText("Conflicting candidates")).toBeInTheDocument();
    expect(within(table).getByText("mfl:a")).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: /Open on map/ })).toHaveAttribute("href", "/routes?imported_track=11");
    expect(screen.getByRole("link", { name: /Download original/ })).toHaveAttribute("href", "/api/tracks/imported/7/source");
    expect(screen.getByRole("link", { name: /Download GeoJSON/ })).toHaveAttribute("href", "/api/tracks/imported/7.geojson");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("explains refusals without storing anything", async () => {
    api.importFile
      .mockRejectedValueOnce(apiError(422, { status: "EMPTY_TRACK", diagnostics: {} }))
      .mockRejectedValueOnce(apiError(401, "Missing or invalid write token"));
    renderPanel();
    await screen.findByText("No track files imported yet.");
    fireEvent.change(screen.getByLabelText("Import track files (CSV, KML, KMZ or GPX)"), {
      target: { files: [kml("empty.kml"), kml("locked.kml"), new File(["x"], "photo.png")] },
    });
    const receipts = await screen.findByRole("list", { name: "Import receipts" });
    expect(receipts).toHaveTextContent("empty.kml: Not stored: the file parsed as EMPTY_TRACK. Nothing was written.");
    expect(receipts).toHaveTextContent("locked.kml: Write access is required");
    expect(receipts).toHaveTextContent("photo.png: Not a track file");
    expect(api.importFile).toHaveBeenCalledTimes(2);
    expect(api.get).not.toHaveBeenCalled();
  });

  it("recomputes candidates and reports the counts", async () => {
    api.list.mockResolvedValue([LISTED]);
    api.refreshCandidates.mockResolvedValue({ imports: 1, tracks: 1, candidates: 2 });
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: /n1\.kml/ }));
    await screen.findByText("Import #7: n1.kml");
    fireEvent.click(screen.getByRole("button", { name: /Recompute candidates/ }));
    expect(await screen.findByRole("status")).toHaveTextContent("Recomputed: 2 candidate link(s) across 1 track(s) in 1 import(s).");
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
  });
});
