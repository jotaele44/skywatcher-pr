import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { liveClient } from "@/api/liveClient";
import { useReplay } from "./useReplay";

const NOW = Date.parse("2026-12-29T15:00:00Z");
const FIELDS = ["hex", "lat", "lon", "alt_baro", "t"];
const answer = (from, over = {}) => ({
  feed: "recording.replay", status: "available", clamped_to_latest: false, ts_utc: new Date(from).toISOString(), fields: FIELDS,
  valid_s: { air: 90, ground: 960 }, window: { end_utc: new Date(from + 20_000).toISOString() },
  frames: [0, 10, 20].map((s) => ({ t: from / 1000 + s, interval_s: 10, aircraft: [["aaaaaa", 18, -66, 9000, from / 1000 + s]] })),
  ...over,
});

describe("playback", () => {
  let onFrame;
  let onLive;
  let onSeek;
  const start = () => renderHook(() => useReplay({ getBox: () => [-68, 17, -65, 19], onFrame, onSeek, onLive }));
  beforeEach(() => {
    vi.useFakeTimers({ now: NOW, shouldAdvanceTime: true });
    onFrame = vi.fn();
    onLive = vi.fn();
    onSeek = vi.fn();
  });
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

  it("plays through an answer and asks for what follows it", async () => {
    const from = NOW - 3_600_000;
    const replay = vi.spyOn(liveClient, "replay").mockImplementation(async (iso) => answer(Date.parse(iso)));
    const { result } = start();
    act(() => result.current.seek(from));
    await waitFor(() => expect(result.current.source).toBe("recording"));
    expect(onFrame.mock.calls[0][3]).toEqual({ reset: true });
    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    expect(replay.mock.calls[1][0]).toBe(new Date(from + 20_000).toISOString());
    expect(onFrame.mock.calls.slice(1).every((call) => call[3].reset === false)).toBe(true);
    act(() => result.current.playPause());
    const { ts } = result.current;
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(result.current.ts).toBe(ts);
  });

  it("returns to live when it catches up instead of jumping back", async () => {
    vi.spyOn(liveClient, "replay")
      .mockImplementationOnce(async (iso) => answer(Date.parse(iso)))
      .mockImplementation(async () => answer(NOW - 1_800_000, { feed: "adsblol.replay", clamped_to_latest: true }));
    const { result } = start();
    act(() => result.current.seek(NOW - 120_000));
    await waitFor(() => expect(result.current.source).toBe("recording"));
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(onLive).toHaveBeenCalledTimes(1);
    expect(result.current.active).toBe(false);
  });

  it("says why there is nothing to play and stays in playback", async () => {
    vi.spyOn(liveClient, "replay").mockResolvedValue({ status: "upstream_unavailable", reason: "adsb.lol has no replay data for this time.", frames: [] });
    const { result } = start();
    act(() => result.current.seek(NOW - 9e7));
    await waitFor(() => expect(result.current.error).toMatch(/no replay data/));
    expect(result.current).toMatchObject({ active: true, playing: false });
    expect(onFrame).not.toHaveBeenCalled();
    // The page was told to clear the map, so no live aircraft stay under REPLAY.
    expect(onSeek).toHaveBeenCalledWith(NOW - 9e7);
    // Play asks again rather than playing frames of an earlier time.
    act(() => result.current.playPause());
    await waitFor(() => expect(liveClient.replay).toHaveBeenCalledTimes(2));
  });

  it("drops an answer that arrives after the return to live", async () => {
    let resolve;
    vi.spyOn(liveClient, "replay").mockReturnValue(new Promise((done) => { resolve = done; }));
    const { result } = start();
    act(() => result.current.seek(NOW - 3_600_000));
    act(() => result.current.goLive());
    await act(async () => resolve(answer(NOW - 3_600_000)));
    expect(onFrame).not.toHaveBeenCalled();
    expect(result.current.active).toBe(false);
  });
});
