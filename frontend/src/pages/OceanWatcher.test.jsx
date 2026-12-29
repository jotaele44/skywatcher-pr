import React from "react";
import "@testing-library/jest-dom/vitest";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { axe } from "vitest-axe";

vi.mock("maplibre-gl", () => ({ default: {}, setWorkerUrl: () => {} }));
const { vessels, track } = vi.hoisted(() => ({ vessels: vi.fn(), track: vi.fn() }));
vi.mock("@/api/oceanClient", () => ({ oceanClient: { vessels, track } }));

import OceanWatcher, { POLL_MS } from "./OceanWatcher";

const ago = (minutes) => new Date(Date.now() - minutes * 60_000).toISOString();
const row = (mmsi, extra = {}) => ({
  record_id: `vessel_${mmsi}`, mmsi, vessel_name: `SYNTHETIC ${mmsi.slice(-1)}`, observed_at: ago(5), lat: 18.5, lon: -66.1,
  sog_kn: 12, cog_deg: 90, heading_deg: 90, nav_status: 0, ship_type: 70, imo: null, call_sign: null, flag: "US",
  destination: null, length_m: null, beam_m: null, draught_m: null, ...extra,
});
const answer = (rows, extra = {}) => ({
  status: rows.length ? "available" : "empty", reason: null, fetched_at_utc: ago(0), count: rows.length, rejected: 0, truncated: false,
  vessels: rows, source: { attribution: ["Open Waters AIS (https://openwaters.io/ais/)", "Second credit"] }, ...extra,
});
const openList = () => fireEvent.click(screen.getByRole("button", { name: "List" }));

beforeEach(() => {
  window.localStorage.clear();
  vessels.mockReset().mockResolvedValue(answer([row("338000001"), row("338000002", { observed_at: ago(300), sog_kn: 0, ship_type: 37 })]));
  track.mockReset();
});
afterEach(() => vi.useRealTimers());

describe("OceanWatcher", () => {
  it("shows counts, every source credit and the limits of the data", async () => {
    const { container } = render(<OceanWatcher />);
    const feed = await screen.findByText("Heard ≤ 30 min");
    await waitFor(() => expect(feed.previousSibling).toHaveTextContent("1"));
    expect(screen.getByRole("link", { name: "Open Waters AIS" })).toHaveAttribute("href", "https://openwaters.io/ais/");
    expect(screen.getByText("Second credit")).toBeInTheDocument();
    expect(screen.getByText(/may still be there/)).toHaveTextContent("Not for navigation");
    openList();
    expect((await axe(container)).violations).toEqual([]);
  });

  it("filters the list and opens a vessel from it", async () => {
    render(<OceanWatcher />);
    openList();
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    fireEvent.change(screen.getByRole("combobox", { name: "Activity" }), { target: { value: "moving" } });
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    fireEvent.click(within(table).getByRole("button", { name: "SYNTHETIC 1" }));
    expect(screen.getByText("Under way using engine")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText(/Search name/), { target: { value: "nothing" } });
    expect(screen.getByText("No vessel matches these filters")).toBeInTheDocument();
  });

  it("loads a track on request and explains why there is none", async () => {
    render(<OceanWatcher />);
    openList();
    fireEvent.click(await screen.findByRole("button", { name: "SYNTHETIC 1" }));
    expect(track).not.toHaveBeenCalled();

    track.mockResolvedValueOnce({ status: "available", hours: 72, fetched_at_utc: "2026-12-29T20:55:00Z", source: { attribution: ["Track-only credit (https://example.org/)"] }, points: [{ lat: 1, lon: 1, new_leg: true }, { lat: 1, lon: 2, new_leg: false }] });
    fireEvent.change(screen.getByRole("combobox", { name: "Track period" }), { target: { value: "72" } });
    fireEvent.click(screen.getByRole("button", { name: "Show track" }));
    expect(await screen.findByText(/2 positions in the 72 hours before 2026-12-29 20:55 UTC/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Track-only credit" })).toBeInTheDocument();
    expect(track).toHaveBeenCalledWith("338000001", expect.objectContaining({ hours: 72 }));

    track.mockResolvedValueOnce({ status: "upstream_unavailable", reason: "Limit reached.", points: [] });
    fireEvent.click(screen.getByRole("button", { name: "Show track" }));
    expect(await screen.findByText("Limit reached.")).toBeInTheDocument();
    expect(screen.queryByText("Track source")).not.toBeInTheDocument();

    // Another vessel must not inherit this one's track.
    fireEvent.click(screen.getByRole("button", { name: "SYNTHETIC 2" }));
    expect(screen.queryByText("Limit reached.")).not.toBeInTheDocument();
  });

  it("keeps the last positions on screen and says they are old when the source fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<OceanWatcher />);
    openList();
    await screen.findByRole("table");
    vessels.mockResolvedValue({ status: "upstream_unavailable", reason: "Source down.", vessels: [], source: { attribution: [] } });
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not updating\. Source down\. Showing positions fetched/);
    expect(screen.getByRole("button", { name: "SYNTHETIC 1" })).toBeInTheDocument();

    vessels.mockResolvedValue(answer([]));
    fireEvent.click(screen.getByRole("button", { name: "Refresh vessel positions" }));
    expect(await screen.findByText("No vessels received")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("does not show zeros when nothing has ever loaded", async () => {
    vessels.mockRejectedValue(new Error("refused"));
    render(<OceanWatcher />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/backend did not answer \(refused\).*No positions are loaded/);
    expect(screen.getByText("Shown").previousSibling).toHaveTextContent("—");
    openList();
    expect(screen.getByText("No positions loaded")).toBeInTheDocument();
  });

  it("passes on the reason when the list was shortened", async () => {
    vessels.mockResolvedValue(answer([row("338000001")], { truncated: true, reason: "Open Waters shortened this list." }));
    render(<OceanWatcher />);
    expect(await screen.findByText("Open Waters shortened this list.")).toBeInTheDocument();
  });
});
