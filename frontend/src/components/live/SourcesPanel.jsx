import React, { useCallback, useEffect, useState } from "react";
import { Circle, Square, X } from "lucide-react";
import { liveClient } from "@/api/liveClient";
import {
  ROLE_LABELS, SOURCE_STATES, allowanceText, formatAge, formatBytes, formatInterval,
} from "@/live/sourcesModel";

const REFRESH_MS = 5000;

function Source({ source }) {
  const state = SOURCE_STATES[source.state] || SOURCE_STATES.idle;
  const allowance = allowanceText(source.allowance);
  return (
    <li className="border-t border-white/10 py-2" aria-label={source.label}>
      <div className="flex items-baseline justify-between gap-2">
        <a href={source.url} target="_blank" rel="noreferrer" className="font-semibold underline decoration-white/30 hover:decoration-white">{source.label}</a>
        <span className={`text-[12px] ${state.tone}`}>{state.label}</span>
      </div>
      <p className="text-[11px] text-slate-400">
        {ROLE_LABELS[source.role] || source.role} · asked every {formatInterval(source.interval_s)} · last answer {formatAge(source.last_success_utc)}
      </p>
      {source.aircraft !== null && (
        <p className="text-[12px]">
          {source.aircraft} aircraft{source.only_here !== null ? `, ${source.only_here} seen only here` : ""}
        </p>
      )}
      {allowance && <p className="text-[11px] text-slate-400">{allowance}</p>}
      {source.reason && <p className="text-[11px] text-amber-200">{source.reason}</p>}
      <p className="text-[11px] text-slate-500">Terms: {source.license}</p>
    </li>
  );
}

export default function SourcesPanel({ onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [recorderError, setRecorderError] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer = null;
    const load = async () => {
      try {
        const next = await liveClient.sources({ signal: controller.signal });
        setData(next);
        setError(null);
      } catch (failure) {
        if (controller.signal.aborted) return;
        setError(failure.message || "The source list could not be loaded.");
      }
      if (!controller.signal.aborted) timer = setTimeout(load, REFRESH_MS);
    };
    load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, []);

  const recorder = data?.recorder;
  const toggleRecorder = useCallback(async () => {
    setBusy(true);
    setRecorderError(null);
    try {
      setData(await (recorder?.recording ? liveClient.stopRecorder() : liveClient.startRecorder()));
    } catch (failure) {
      setRecorderError(failure.message || "The recorder did not respond.");
    } finally {
      setBusy(false);
    }
  }, [recorder?.recording]);

  return (
    <div role="dialog" aria-label="Data sources" className="pointer-events-auto absolute right-14 top-12 z-30 w-80 max-w-[calc(100vw-5rem)] overflow-y-auto rounded-md border border-white/10 bg-[#283048]/95 p-3 text-[13px] text-slate-100 shadow-xl scrollbar-thin" style={{ maxHeight: "calc(100% - 4rem)" }}>
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-bold">Data sources</h2>
        <button type="button" onClick={onClose} aria-label="Close data sources" className="rounded p-1 hover:bg-white/10"><X className="h-4 w-4" /></button>
      </div>
      {!data && !error && <p role="status" className="text-slate-300">Loading…</p>}
      {error && <p role="alert" className="mb-2 text-red-300">Sources unavailable: {error}</p>}
      {recorder && (
        <section aria-label="Recorder" className="mb-2 rounded border border-white/15 bg-slate-900/50 p-2">
          <div className="flex items-center justify-between gap-2">
            <p className="flex items-center gap-1.5 font-semibold">
              <span aria-hidden="true" className={`h-2 w-2 rounded-full ${recorder.recording ? "bg-red-500" : "bg-slate-500"}`} />
              {recorder.recording ? "Recording" : "Not recording"}
            </p>
            <button type="button" onClick={toggleRecorder} disabled={busy} className="flex items-center gap-1.5 rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-50">
              {recorder.recording ? <Square className="h-3 w-3" /> : <Circle className="h-3 w-3 fill-red-500 text-red-500" />}
              {recorder.recording ? "Stop recording" : "Start recording"}
            </button>
          </div>
          <p className="mt-1 text-[11px] text-slate-400">
            {recorder.recording ? `${recorder.rows_written.toLocaleString("en-US")} positions since ${recorder.since_utc.slice(0, 16).replace("T", " ")} UTC. ` : "Positions are stored on this computer only. "}
            {recorder.retention_days > 0 ? `Kept ${recorder.retention_days} days. ` : "Kept until you delete them. "}
            Database: {formatBytes(recorder.database_bytes)}.
          </p>
          {recorder.error && <p role="alert" className="mt-1 text-[12px] text-red-300">{recorder.error}</p>}
          {recorderError && recorderError !== recorder.error && <p role="alert" className="mt-1 text-[12px] text-red-300">{recorderError}</p>}
        </section>
      )}
      {data && (
        <>
          <ul>{data.sources.map((source) => <Source key={source.id} source={source} />)}</ul>
          <p className="border-t border-white/10 pt-2 text-[11px] text-slate-400">
            Counts cover {Math.round(data.area.radius_nm)} NM around {data.area.lat.toFixed(2)}, {data.area.lon.toFixed(2)}. {data.note}
          </p>
        </>
      )}
    </div>
  );
}
