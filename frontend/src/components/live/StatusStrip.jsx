import React, { useEffect, useState } from "react";
import { liveClient } from "@/api/liveClient";
import { formatAge } from "@/live/sourcesModel";
import { utcClock, zoneAbbreviation, zoneClock } from "@/live/timelineModel";

const REFRESH_MS = 10_000;

function FeedAges() {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let timer = null;
    const load = async () => {
      try {
        setData(await liveClient.sources({ signal: controller.signal }));
        setFailed(false);
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      }
      if (!controller.signal.aborted) timer = setTimeout(load, REFRESH_MS);
    };
    load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);
  if (failed) return <p className="text-amber-200">Feed status unavailable</p>;
  if (!data) return null;
  return (
    <>
      <p>
        {data.sources.map((source, index) => (
          <span key={source.id} className={source.state === "down" ? "text-red-300" : source.state === "waiting" ? "text-amber-200" : ""}>
            {index > 0 && " · "}{source.label} {formatAge(source.last_success_utc)}
          </span>
        ))}
      </p>
      <p>{data.recorder.recording ? <><span aria-hidden="true" className="mr-1 inline-block h-2 w-2 rounded-full bg-red-500" />Recording</> : "Not recording"}</p>
    </>
  );
}

const TONES = {
  live: "border-emerald-400/40 text-emerald-200",
  replay: "border-sky-300 text-sky-100",
  warn: "border-amber-400/40 text-amber-200",
  muted: "border-white/20 text-slate-300",
  error: "border-red-400/50 text-red-200",
};

/** What the map shows right now. In playback it cannot be hidden. */
export default function StatusStrip({ status, counts, showDetails, replay, timeZone, onLive, onClearFilters, scale3d, problem }) {
  return (
    <div className={`pointer-events-auto max-w-full rounded-md border px-2 py-1 text-[11px] ${replay.active ? "bg-sky-950/95" : "bg-slate-900/80"} ${TONES[status.tone]}`}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <p role="status" aria-live="polite" className="font-mono font-semibold uppercase tracking-wide">{status.text}</p>
        {replay.active && (
          <>
            <span className="font-mono">{zoneClock(replay.ts, timeZone)} {zoneAbbreviation(replay.ts, timeZone)} · {utcClock(replay.ts)} UTC</span>
            <button type="button" onClick={onLive} className="rounded border border-sky-300/60 px-1.5 hover:bg-white/10">Back to live</button>
          </>
        )}
      </div>
      {counts.hidden > 0 && (
        <p className="text-amber-200">
          {counts.hidden} hidden by filters{" "}
          <button type="button" onClick={onClearFilters} className="underline">Show all</button>
        </p>
      )}
      {showDetails && (
        <div className="text-slate-300">
          <p>{counts.military} military · {counts.ground} on the ground</p>
          {!replay.active && <FeedAges />}
        </div>
      )}
      {scale3d && <p className="text-slate-300">Heights drawn {scale3d}× taller</p>}
      {problem && <p role="alert" className="text-red-300">{problem}</p>}
    </div>
  );
}
