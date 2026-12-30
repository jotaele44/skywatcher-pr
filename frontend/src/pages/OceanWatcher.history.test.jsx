import React from "react";
import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";

vi.mock("maplibre-gl", () => ({ default: {}, setWorkerUrl: () => {} }));
const client = vi.hoisted(() => ({
  vessels: vi.fn(), track: vi.fn(), historyStatus: vi.fn(), historyAvailable: vi.fn(), historyVessels: vi.fn(),
  historyTrack: vi.fn(), historyCorridors: vi.fn(), importDays: vi.fn(), cancelImports: vi.fn(), removeDay: vi.fn(),
}));
vi.mock("@/api/oceanClient", () => ({ oceanClient: client }));

import { IMPORT_POLL_MS } from "@/ocean/useOceanHistory";
import OceanWatcher, { POLL_MS } from "./OceanWatcher";

const source = { attribution: ["NOAA test credit (https://example.org/noaa)"] };
const stored = (day) => ({ day, vessels: 9, area_rows: 1234, kept_rows: 600, rejected_rows: 0, thin_minutes: 5, imported_at: "2026-12-30T00:00:00Z" });
const status = (days = [], imports = []) => ({
  days: days.map(stored), imports, storage_bytes: 3_000_000, first_year: 2025, max_import_days: 31, coverage_note: "It may still have been there.", source,
});
const job = (day, state, extra = {}) => ({ day, status: state, bytes_done: 0, bytes_total: 0, message: null, ...extra });
const vessel = (extra = {}) => ({
  record_id: "vessel_x", mmsi: "338000001", vessel_name: "PAST ONE", observed_at: "2026-09-15T11:50:00Z", lat: 18.5, lon: -66.1, sog_kn: 9,
  cog_deg: 90, heading_deg: null, nav_status: 0, ship_type: 70, imo: null, call_sign: null, flag: null, destination: null,
  length_m: null, beam_m: null, draught_m: null, ...extra,
});
const corridors = (extra = {}) => ({
  day: "2026-09-15", baseline_days: 2, min_baseline_days: 7,
  corridors: [{ corridor_id: "sj_corridor", name: "San Juan regional corridor", vessels: 63, average: 50.5, lowest: 40, highest: 61, outside_range: null }], ...extra,
});
const openHistory = () => fireEvent.click(screen.getByRole("button", { name: "History" }));

beforeEach(() => {
  window.localStorage.clear();
  Object.values(client).forEach((mock) => mock.mockReset());
  client.vessels.mockResolvedValue({ status: "empty", vessels: [], fetched_at_utc: new Date().toISOString(), source });
  client.historyStatus.mockResolvedValue(status(["2026-09-15", "2026-09-14"]));
  client.historyAvailable.mockImplementation(async (year) => ({ status: "available", days: { [`${year}-09-14`]: 250e6, [`${year}-09-15`]: 290e6 } }));
  client.historyVessels.mockImplementation(async (day, { until }) => ({ day, until, count: 1, vessels: [vessel()] }));
  client.historyCorridors.mockResolvedValue(corridors());
});
afterEach(() => vi.useRealTimers());

describe("OceanWatcher history", () => {
  it("asks for no history until it is opened, and for no live positions while it is", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<OceanWatcher />);
    await waitFor(() => expect(client.vessels).toHaveBeenCalledTimes(1));
    expect(client.historyStatus).not.toHaveBeenCalled();
    expect(client.historyAvailable).not.toHaveBeenCalled();
    openHistory();
    await screen.findByLabelText("Imported day");
    await act(() => vi.advanceTimersByTimeAsync(3 * POLL_MS));
    expect(client.vessels).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: "Refresh vessel positions" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Live" }));
    await waitFor(() => expect(client.vessels).toHaveBeenCalledTimes(2));
  });

  it("shows a stored day at the selected time, with ages counted from it", async () => {
    const { container } = render(<OceanWatcher />);
    openHistory();
    await waitFor(() => expect(screen.getByText("Heard ≤ 30 min").previousSibling).toHaveTextContent("1"));
    fireEvent.click(screen.getByRole("button", { name: "List" }));
    fireEvent.click(screen.getByRole("button", { name: "PAST ONE" }));
    expect(screen.getByText("10 min before the selected time")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "NOAA test credit" })).toBeInTheDocument();
    expect((await axe(container)).violations).toEqual([]);

    fireEvent.change(screen.getByRole("slider"), { target: { value: "800" } });
    await waitFor(() => expect(client.historyVessels).toHaveBeenLastCalledWith("2026-09-15", expect.objectContaining({ until: 800 })));
    expect(await screen.findByText("2 h before the selected time")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Heard ≤ 30 min").previousSibling).toHaveTextContent("0"));
  });

  it("loads a stored track over the chosen days and drops it with the day", async () => {
    client.historyTrack.mockResolvedValue({ start: "2026-09-09", end: "2026-09-15", count: 2, source, points: [{ lat: 1, lon: 1, new_leg: true }, { lat: 1, lon: 2, new_leg: false }] });
    render(<OceanWatcher />);
    openHistory();
    fireEvent.click(screen.getByRole("button", { name: "List" }));
    fireEvent.click(await screen.findByRole("button", { name: "PAST ONE" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Track period" }), { target: { value: "7" } });
    fireEvent.click(screen.getByRole("button", { name: "Show track" }));
    expect(await screen.findByText(/2 stored positions from 2026-09-09 to 2026-09-15, on imported days only/)).toBeInTheDocument();
    expect(client.historyTrack).toHaveBeenCalledWith("338000001", expect.objectContaining({ start: "2026-09-09", end: "2026-09-15" }));
    fireEvent.change(screen.getByLabelText("Imported day"), { target: { value: "2026-09-14" } });
    await waitFor(() => expect(screen.queryByText(/2 stored positions/)).not.toBeInTheDocument());
    expect(client.track).not.toHaveBeenCalled();
  });

  it("marks a corridor only when the backend does, and says how many days it rests on", async () => {
    render(<OceanWatcher />);
    openHistory();
    const table = await screen.findByRole("region", { name: "Vessels per corridor" });
    expect(table).toHaveTextContent("50.5 (40–61)");
    expect(table).toHaveTextContent("2 other imported days. A day is marked as unusual only with at least 7 other days.");
    expect(table).not.toHaveTextContent("Above every other day");
    client.historyCorridors.mockResolvedValue(corridors({ baseline_days: 7, corridors: [{ ...corridors().corridors[0], outside_range: "above" }] }));
    fireEvent.change(screen.getByLabelText("Imported day"), { target: { value: "2026-09-14" } });
    expect(await screen.findByText("Above every other day")).toBeInTheDocument();
  });

  it("shows the download size, then imports, follows, cancels and retries", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    client.historyStatus.mockResolvedValue(status());
    render(<OceanWatcher />);
    openHistory();
    expect(await screen.findByText(/No days are stored on this computer yet/)).toBeInTheDocument();
    const year = new Date().getUTCFullYear();
    expect(await screen.findByText(/1 day, 290 MB to download/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("First day"), { target: { value: `${year}-09-13` } });
    expect(screen.getByText("NOAA has not published 1 of these 3 days.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("First day"), { target: { value: `${year}-09-14` } });
    expect(screen.getByText(/2 days, 540 MB to download/)).toBeInTheDocument();

    const running = status([], [job("2026-09-15", "QUEUED"), job("2026-09-14", "RUNNING", { bytes_done: 125, bytes_total: 250 })]);
    client.importDays.mockResolvedValue(running);
    client.historyStatus.mockResolvedValue(running);
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    expect(await screen.findByText("Importing 50 %")).toBeInTheDocument();
    expect(client.importDays).toHaveBeenCalledWith(`${year}-09-14`, `${year}-09-15`);
    const before = client.historyStatus.mock.calls.length;
    await act(() => vi.advanceTimersByTimeAsync(2 * IMPORT_POLL_MS));
    expect(client.historyStatus.mock.calls.length).toBeGreaterThan(before);

    const cancelled = status([], [job("2026-09-14", "CANCELLED")]);
    client.cancelImports.mockResolvedValue(cancelled);
    client.historyStatus.mockResolvedValue(cancelled);
    fireEvent.click(screen.getByRole("button", { name: "Cancel imports" }));
    expect(await screen.findByText("Cancelled")).toBeInTheDocument();
    client.importDays.mockRejectedValue(new Error("Writes are refused."));
    fireEvent.click(screen.getByRole("button", { name: "Try 2026-09-14 again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Writes are refused.");
    expect(client.importDays).toHaveBeenLastCalledWith("2026-09-14", "2026-09-14");
  });

  it("removes a stored day only after a second click", async () => {
    client.removeDay.mockResolvedValue(status(["2026-09-14"]));
    render(<OceanWatcher />);
    openHistory();
    const list = await screen.findByRole("list", { name: "Stored days" });
    fireEvent.click(within(list).getByRole("button", { name: "Remove 2026-09-15…" }));
    expect(client.removeDay).not.toHaveBeenCalled();
    fireEvent.click(within(list).getByRole("button", { name: "Remove 2026-09-15" }));
    await waitFor(() => expect(client.removeDay).toHaveBeenCalledWith("2026-09-15"));
    await waitFor(() => expect(screen.getByLabelText("Imported day")).toHaveValue("2026-09-14"));
  });

  it("explains an unreachable archive without hiding stored days", async () => {
    client.historyAvailable.mockResolvedValue({ status: "upstream_unavailable", reason: "The NOAA archive could not be reached.", days: {} });
    render(<OceanWatcher />);
    openHistory();
    expect(await screen.findByText("The NOAA archive could not be reached.")).toBeInTheDocument();
    expect(screen.getByLabelText("Imported day")).toHaveValue("2026-09-15");
    expect(screen.getByRole("button", { name: "Import" })).toBeDisabled();
  });
});
