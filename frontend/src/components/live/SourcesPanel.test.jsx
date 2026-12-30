import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import SourcesPanel from "./SourcesPanel";
import { liveClient } from "@/api/liveClient";
import { allowanceText, formatAge, formatBytes, formatInterval } from "@/live/sourcesModel";

const report = (recording = false) => ({
  area: { lat: 18.25, lon: -66.65, radius_nm: 250 },
  note: "It may still be there.",
  recorder: { recording, since_utc: recording ? "2026-12-29T10:00:00Z" : null, rows_written: 1234, error: null, retention_days: 30, database_bytes: 5 * 1024 * 1024 },
  sources: [
    { id: "adsbfi", label: "adsb.fi", role: "primary", state: "up", reason: null, last_success_utc: new Date().toISOString(), interval_s: 5, aircraft: 118, only_here: 79, allowance: { limit: null, remaining: null, resets_at_utc: null }, license: "personal", url: "https://adsb.fi" },
    { id: "opensky", label: "OpenSky Network", role: "secondary", state: "down", reason: "The feed could not be reached.", last_success_utc: null, interval_s: 600, aircraft: null, only_here: null, allowance: { limit: 400, remaining: 398, resets_at_utc: "2026-12-30T01:30:00Z" }, license: "research", url: "https://opensky-network.org" },
  ],
});

afterEach(() => vi.restoreAllMocks());

describe("sources panel", () => {
  it("shows each feed's health, contribution and allowance", async () => {
    vi.spyOn(liveClient, "sources").mockResolvedValue(report());
    render(<SourcesPanel onClose={() => {}} />);
    const fi = await screen.findByRole("listitem", { name: "adsb.fi" });
    expect(within(fi).getByText("Receiving")).toBeInTheDocument();
    expect(within(fi).getByText("118 aircraft, 79 seen only here")).toBeInTheDocument();
    const sky = screen.getByRole("listitem", { name: "OpenSky Network" });
    expect(within(sky).getByText("Not answering")).toBeInTheDocument();
    expect(within(sky).getByText("398 of 400 left today, resets 01:30 UTC")).toBeInTheDocument();
    expect(within(sky).queryByText(/aircraft/)).toBeNull();
  });

  it("starts and stops the recorder", async () => {
    vi.spyOn(liveClient, "sources").mockResolvedValue(report());
    const start = vi.spyOn(liveClient, "startRecorder").mockResolvedValue(report(true));
    const stop = vi.spyOn(liveClient, "stopRecorder").mockResolvedValue(report(false));
    render(<SourcesPanel onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Start recording" }));
    fireEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    expect(await screen.findByText("Not recording")).toBeInTheDocument();
    expect(start).toHaveBeenCalledTimes(1);
    expect(stop).toHaveBeenCalledTimes(1);
  });

  it("says why recording did not start by itself, once", async () => {
    const failed = report();
    failed.recorder.error = "Another Skywatcher window is already recording.";
    vi.spyOn(liveClient, "sources").mockResolvedValue(failed);
    vi.spyOn(liveClient, "startRecorder").mockRejectedValue(new Error(failed.recorder.error));
    render(<SourcesPanel onClose={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("already recording");
    fireEvent.click(screen.getByRole("button", { name: "Start recording" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Start recording" })).toBeEnabled());
    expect(screen.getAllByRole("alert")).toHaveLength(1);
  });

  it("explains a refusal and a failed load", async () => {
    vi.spyOn(liveClient, "sources").mockResolvedValue(report());
    vi.spyOn(liveClient, "startRecorder").mockRejectedValue(new Error("Guest session: changes are refused"));
    const { unmount } = render(<SourcesPanel onClose={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Start recording" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Guest session");
    expect(screen.getByRole("button", { name: "Start recording" })).toBeEnabled();
    unmount();
    liveClient.sources.mockRejectedValue(new Error("offline"));
    render(<SourcesPanel onClose={() => {}} />);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Sources unavailable: offline"));
  });
});

describe("sources wording", () => {
  it("formats times, sizes and allowances", () => {
    expect([5, 60, 600, 7200].map(formatInterval)).toEqual(["5 s", "60 s", "10 min", "2 h"]);
    expect(formatAge("2026-12-29T00:00:00Z", Date.parse("2026-12-29T00:00:42Z"))).toBe("42 s ago");
    expect(formatAge(null)).toBe("never");
    expect([null, 2048, 5 * 1024 ** 2, 3 * 1024 ** 3].map(formatBytes)).toEqual(["none yet", "2 KB", "5.0 MB", "3.00 GB"]);
    expect(allowanceText({ limit: null })).toBeNull();
  });
});
