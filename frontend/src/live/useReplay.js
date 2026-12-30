import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { liveClient } from "@/api/liveClient";
import { DEFAULT_SPEED, carryForward, frameIndexAt } from "./timelineModel.js";

const CAUGHT_UP_MS = 15_000;
const LIVE = Object.freeze({
  active: false, playing: false, loading: false, ts: null, error: null, notice: null, source: null,
});

/**
 * Playback of past aircraft. The backend answers from this computer's recording
 * where there is one and from adsb.lol's history elsewhere, a few minutes at a
 * time; this hook steps through the answers and asks for the next one.
 *
 * `getBox()` returns the request box or null; `onFrame(frame, fields, source,
 * { reset })` draws a frame; `onSeek(ts)` runs before a jump, so that nothing from
 * another time stays on the map if the answer is late or fails; `onLive()` runs
 * when playback ends.
 */
export function useReplay({ getBox, onFrame, onSeek, onLive }) {
  const [state, setState] = useState(() => ({ ...LIVE, speed: DEFAULT_SPEED }));
  const stateRef = useRef(state);
  stateRef.current = state;
  const callbacks = useRef({ getBox, onFrame, onSeek, onLive });
  callbacks.current = { getBox, onFrame, onSeek, onLive };
  const run = useRef({ frames: [], fields: [], index: -1, end: 0, timer: null, retry: null, controller: null, source: null });

  // The ref follows at once: timers and answers check it between renders.
  const update = useCallback((patch) => {
    stateRef.current = { ...stateRef.current, ...patch };
    setState(stateRef.current);
  }, []);

  const halt = useCallback(() => {
    clearTimeout(run.current.timer);
    clearTimeout(run.current.retry);
    run.current.controller?.abort();
  }, []);

  const goLive = useCallback(() => {
    halt();
    Object.assign(run.current, { frames: [], index: -1 });
    if (!stateRef.current.active) return;
    update(LIVE);
    callbacks.current.onLive();
  }, [halt, update]);

  const show = useCallback((index, reset = false) => {
    const r = run.current;
    const frame = r.frames[index];
    if (!frame) return;
    r.index = index;
    update({ ts: frame.t * 1000 });
    callbacks.current.onFrame(frame, r.fields, r.source, { reset });
  }, [update]);

  const loadRef = useRef(/** @type {(ts: number, options?: {reset?: boolean, continued?: boolean}) => Promise<void>} */ (async () => {}));

  const schedule = useCallback(() => {
    const r = run.current;
    clearTimeout(r.timer);
    const frame = r.frames[r.index];
    const { active, playing, loading, speed } = stateRef.current;
    if (!frame || !active || !playing || loading) return;
    const next = r.frames[r.index + 1];
    const waitS = next ? next.t - frame.t : Math.max(1, r.end / 1000 - frame.t);
    r.timer = setTimeout(() => {
      if (next) {
        show(r.index + 1);
        schedule();
      } else {
        loadRef.current(r.end, { reset: false, continued: true });
      }
    }, (waitS * 1000) / speed);
  }, [show]);

  const load = useCallback(async (ts, { reset = true, continued = false } = {}) => {
    halt();
    const r = run.current;
    if (ts >= Date.now() - CAUGHT_UP_MS) {
      goLive();
      return;
    }
    update({ active: true, ts, loading: true, error: null });
    if (reset) {
      Object.assign(r, { frames: [], index: -1 });
      callbacks.current.onSeek(ts);
    }
    const box = callbacks.current.getBox();
    if (!box) { // the map is still starting
      r.retry = setTimeout(() => loadRef.current(ts, { reset, continued }), 300);
      return;
    }
    const controller = new AbortController();
    r.controller = controller;
    try {
      const windowS = Math.min(1800, Math.max(300, stateRef.current.speed * 10));
      const answer = await liveClient.replay(new Date(ts).toISOString(), box, { windowS, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (continued && answer.clamped_to_latest) { // played up to the present
        goLive();
        return;
      }
      if (answer.status !== "available" || !answer.frames?.length) {
        update({ loading: false, playing: false, error: answer.reason || "No positions for this time." });
        return;
      }
      const recorded = answer.feed === "recording.replay";
      r.source = recorded ? "recording" : "adsblol";
      r.fields = answer.fields;
      r.frames = recorded ? carryForward(answer.frames, answer.fields, answer.valid_s) : answer.frames;
      r.end = Date.parse(answer.window?.end_utc || "") || (r.frames[r.frames.length - 1].t + 10) * 1000;
      const notices = [
        answer.recording_error,
        answer.clamped_to_latest && "adsb.lol has not published that time yet; this is its newest half hour.",
        answer.thinning?.one_in > 1 && `Many positions: showing one in ${answer.thinning.one_in} per aircraft.`,
      ].filter(Boolean);
      update({ loading: false, source: r.source, notice: notices.join(" ") || null });
      show(Math.max(0, frameIndexAt(r.frames, answer.clamped_to_latest ? Date.parse(answer.ts_utc) : ts)), reset);
      schedule();
    } catch (failure) {
      if (controller.signal.aborted) return;
      update({ loading: false, playing: false, error: failure.message || "Playback request failed." });
    }
  }, [goLive, halt, schedule, show, update]);
  loadRef.current = load;

  useEffect(() => halt, [halt]);

  const controls = useMemo(() => ({
    /** Jump to an instant; starts playback mode when live. */
    seek(ts, { playing = stateRef.current.active ? stateRef.current.playing : true } = {}) {
      update({ playing });
      load(ts);
    },
    playPause() {
      const playing = !stateRef.current.playing;
      update({ playing, error: null });
      if (!playing) clearTimeout(run.current.timer);
      else if (run.current.index < 0) load(stateRef.current.ts);
      else schedule();
    },
    step(direction) {
      const r = run.current;
      clearTimeout(r.timer);
      update({ playing: false });
      const frame = r.frames[r.index];
      if (r.frames[r.index + direction]) show(r.index + direction);
      else if (frame) load(direction > 0 ? r.end : frame.t * 1000 - 10_000, { reset: false });
    },
    setSpeed(speed) {
      update({ speed });
      schedule();
    },
    /** Ask again for the same instant, e.g. after the map moved. */
    reload() {
      if (stateRef.current.active && stateRef.current.ts) load(stateRef.current.ts, { reset: false });
    },
    goLive,
  }), [goLive, load, schedule, show, update]);

  return { ...state, ...controls };
}
