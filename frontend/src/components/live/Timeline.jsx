import React, { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Pause, Play, SkipBack, SkipForward, X } from "lucide-react";
import { liveClient } from "@/api/liveClient";
import {
  DAY_MS, MINUTE_MS, SPEEDS, bucketState, dayStart, shiftDate, utcClock, zoneAbbreviation, zoneClock, zoneDate,
} from "@/live/timelineModel";

const REFRESH_MS = 60_000;
const SOURCE_LABELS = { recording: "Your recording", adsblol: "adsb.lol history" };
const button = "flex h-8 min-w-8 items-center justify-center rounded border border-white/20 px-1.5 hover:bg-white/10 disabled:opacity-40";

function useActivity(start) {
  const [state, setState] = useState(/** @type {{start: number, buckets: any[], bucketS: number, error: string | null}} */ ({ start: 0, buckets: [], bucketS: 900, error: null }));
  useEffect(() => {
    if (!Number.isFinite(start)) return undefined;
    const controller = new AbortController();
    let timer = null;
    const load = async () => {
      try {
        const answer = await liveClient.activity(new Date(start).toISOString(), { signal: controller.signal });
        setState({ start, buckets: answer.buckets || [], bucketS: answer.bucket_s || 900, error: answer.status === "available" ? null : answer.reason });
      } catch (failure) {
        if (controller.signal.aborted) return;
        setState({ start, buckets: [], bucketS: 900, error: failure.message || "The recording overview could not be loaded." });
      }
      if (!controller.signal.aborted && start + DAY_MS > Date.now()) timer = setTimeout(load, REFRESH_MS);
    };
    load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [start]);
  return state.start === start ? state : { start, buckets: [], bucketS: 900, error: null };
}

/**
 * One day in quarter hours: what this computer recorded, and where it was not
 * recording. Drag or use the arrow keys to go to a time; the backend plays the
 * recording where there is one and adsb.lol's history elsewhere.
 */
export default function Timeline({ replay, timeZone, onClose }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 10_000);
    return () => clearInterval(timer);
  }, []);
  const [date, setDate] = useState(() => zoneDate(replay.ts ?? Date.now(), timeZone));
  // Playback that runs past midnight takes the timeline with it.
  const playedDate = replay.active ? zoneDate(replay.ts, timeZone) : null;
  useEffect(() => { if (playedDate) setDate(playedDate); }, [playedDate]);
  const start = useMemo(() => dayStart(date, timeZone), [date, timeZone]);
  const { buckets, bucketS, error } = useActivity(start);
  const barRef = useRef(null);
  const [drag, setDrag] = useState(/** @type {number | null} */ (null));

  const at = drag ?? (replay.active ? replay.ts : now);
  const top = Math.max(1, ...buckets.map((bucket) => bucket.aircraft));
  const position = Math.min(100, Math.max(0, ((at - start) / DAY_MS) * 100));
  const inDay = at >= start && at < start + DAY_MS;
  const timeAt = (event) => {
    const rect = barRef.current.getBoundingClientRect();
    const share = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
    return Math.min(Date.now(), start + Math.round((share * DAY_MS) / MINUTE_MS) * MINUTE_MS);
  };
  const seek = (ts) => replay.seek(Math.min(Date.now(), ts));
  const goToDay = (next) => {
    if (!Number.isFinite(dayStart(next, timeZone))) return;
    setDate(next);
    // Same time of day; live has no time to keep, so only the overview changes.
    if (replay.active) seek(dayStart(next, timeZone) + (replay.ts - start));
  };
  const onKeyDown = (event) => {
    const steps = { ArrowLeft: -1, ArrowRight: 1, PageDown: -15, PageUp: 15 };
    if (event.key === "Home") seek(start);
    else if (steps[event.key]) seek(at + steps[event.key] * MINUTE_MS);
    else return;
    event.preventDefault();
  };
  const zone = zoneAbbreviation(at, timeZone);
  const today = zoneDate(now, timeZone);

  return (
    <div role="region" aria-label="Timeline" className="pointer-events-auto z-30 shrink-0 border-t border-white/10 bg-[#283048]/95 px-3 py-2 text-[12px] text-slate-100 shadow-2xl">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <div className="flex items-center gap-1">
          <button type="button" className={button} aria-label="Previous day" onClick={() => goToDay(shiftDate(date, -1))}><ChevronLeft className="h-4 w-4" /></button>
          <input type="date" value={date} max={today} aria-label={`Day (${zone})`} onChange={(event) => goToDay(event.target.value)} className="h-8 rounded border border-white/20 bg-slate-900/70 px-1.5 [color-scheme:dark]" />
          <button type="button" className={button} aria-label="Next day" disabled={date >= today} onClick={() => goToDay(shiftDate(date, 1))}><ChevronRight className="h-4 w-4" /></button>
        </div>
        <div className="flex items-center gap-1">
          <button type="button" className={button} aria-label="One step back" disabled={!replay.active} onClick={() => replay.step(-1)}><SkipBack className="h-4 w-4" /></button>
          <button
            type="button" className={`${button} gap-1 px-2.5`}
            onClick={() => (replay.active ? replay.playPause() : replay.seek(Date.now() - 60 * MINUTE_MS, { playing: true }))}
          >
            {replay.playing ? <Pause className="h-4 w-4" aria-hidden="true" /> : <Play className="h-4 w-4" aria-hidden="true" />}
            {replay.active ? (replay.playing ? "Pause" : "Play") : "Play the last hour"}
          </button>
          <button type="button" className={button} aria-label="One step forward" disabled={!replay.active} onClick={() => replay.step(1)}><SkipForward className="h-4 w-4" /></button>
          <select aria-label="Playback speed" value={replay.speed} onChange={(event) => replay.setSpeed(Number(event.target.value))} className="h-8 rounded border border-white/20 bg-slate-900/70 px-1">
            {SPEEDS.map((speed) => <option key={speed} value={speed}>{speed}×</option>)}
          </select>
        </div>
        <p className="font-mono" data-testid="timeline-clock">
          {zoneClock(at, timeZone)} {zone} · {utcClock(at)} UTC
        </p>
        <p className={replay.active ? "font-semibold text-sky-200" : "text-emerald-200"}>
          {replay.active ? (replay.loading ? "Loading…" : SOURCE_LABELS[replay.source] || "Playback") : "Live"}
        </p>
        <div className="ml-auto flex items-center gap-1">
          {replay.active && <button type="button" className={`${button} px-2.5`} onClick={replay.goLive}>Return to live</button>}
          <button type="button" className={button} aria-label="Close timeline" onClick={onClose}><X className="h-4 w-4" /></button>
        </div>
      </div>

      <div
        ref={barRef} role="slider" tabIndex={0} aria-label="Time of day"
        aria-valuemin={0} aria-valuemax={1440} aria-valuenow={Math.min(1440, Math.max(0, Math.round((at - start) / MINUTE_MS)))}
        aria-valuetext={`${zoneClock(at, timeZone, false)} ${zone}`}
        className="relative mt-2 flex h-10 touch-none cursor-pointer items-end rounded-sm bg-slate-900/70 outline-none focus-visible:ring-2 focus-visible:ring-sky-300"
        onKeyDown={onKeyDown}
        onPointerDown={(event) => { event.currentTarget.setPointerCapture(event.pointerId); setDrag(timeAt(event)); }}
        onPointerMove={(event) => { if (drag !== null) setDrag(timeAt(event)); }}
        onPointerUp={(event) => { if (drag !== null) { setDrag(null); seek(timeAt(event)); } }}
        onPointerCancel={() => setDrag(null)}
      >
        {buckets.map((bucket) => {
          const state = bucketState(bucket, bucketS, now);
          const height = state === "recorded" ? 15 + (85 * bucket.aircraft) / top : state === "empty" ? 6 : 100;
          return (
            <span
              key={bucket.t} data-state={state} className="flex-1"
              title={`${zoneClock(bucket.t * 1000, timeZone, false)}: ${{ recorded: `${bucket.aircraft} aircraft recorded`, empty: "recording, no aircraft seen", none: "not recording", future: "not yet" }[state]}`}
              style={{
                height: `${height}%`,
                background: state === "recorded" ? "#38bdf8" : state === "empty" ? "#64748b" : state === "none" ? "repeating-linear-gradient(135deg, #334155 0 2px, transparent 2px 6px)" : "transparent",
              }}
            />
          );
        })}
        {inDay && <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 w-0.5 bg-white" style={{ left: `${position}%` }} />}
      </div>
      <div aria-hidden="true" className="mt-0.5 flex justify-between font-mono text-[10px] text-slate-400">
        {["00", "06", "12", "18", "24"].map((hour) => <span key={hour}>{hour}:00</span>)}
      </div>
      <p className="mt-1 text-[11px] text-slate-400">
        Blue: aircraft you recorded, per 15 minutes. Striped: not recording; adsb.lol history plays there if it has any.
      </p>
      {(error || replay.error) && <p role="alert" className="mt-1 text-[12px] text-amber-200">{[replay.error, error].filter(Boolean).join(" ")}</p>}
      {replay.active && replay.notice && <p role="status" className="mt-1 text-[12px] text-amber-200">{replay.notice}</p>}
    </div>
  );
}
