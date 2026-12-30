import React from "react";
import { X } from "lucide-react";
import {
  callsignOf, describeAircraft, formatAgeS, formatAltitude, formatSpeed, positionAgeS,
} from "@/live/aircraftModel";
import { FEEDS, POSITION_TYPES, positionTypeOf } from "@/live/filters";

function Row({ label, value }) {
  return (
    <div className="flex justify-between gap-2 border-b border-white/5 py-0.5">
      <dt className="text-slate-400">{label}</dt>
      <dd className="text-right font-mono">{value ?? "n/a"}</dd>
    </div>
  );
}

const feedLabel = (id) => FEEDS.find((feed) => feed.id === id)?.label || id;

/** The selected aircraft: a plain sentence, every value, then its sources. */
export default function AircraftCard({ ac, details, units, nowMs, replaySource = null, onClear, onFollow, following, onIsolate, isolating, className = "" }) {
  const age = positionAgeS(ac, nowMs);
  const time = ac.updated_ms ? new Date(ac.updated_ms).toISOString().slice(11, 19) : null;
  const toggle = (on) => `rounded border px-2 py-0.5 ${on ? "border-white bg-white text-slate-900" : "border-white/20 hover:bg-white/10"}`;
  return (
    <section aria-label="Selected aircraft" className={`text-slate-100 ${className}`}>
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-lg font-bold leading-tight">{callsignOf(ac)}</p>
          <p className="text-[11px] text-slate-400">
            {[ac.registration, ac.type, ac.military ? "military" : null].filter(Boolean).join(" · ") || ac.hex}
          </p>
          {ac.description && <p className="text-[11px] text-slate-400">{ac.description}</p>}
        </div>
        <button type="button" onClick={onClear} aria-label="Clear selection" className="rounded p-1 hover:bg-white/10"><X className="h-4 w-4" /></button>
      </div>
      <p className="mt-1.5 text-[13px]">{describeAircraft(ac, units)}</p>
      <dl className="mt-2 text-[12px]">
        <Row label="Hex" value={ac.hex?.toUpperCase()} />
        <Row label="Squawk" value={ac.squawk} />
        <Row label="Altitude" value={formatAltitude(ac.alt_baro, units)} />
        <Row label="Geom. altitude" value={formatAltitude(ac.alt_geom, units)} />
        <Row label="Ground speed" value={formatSpeed(ac.gs, units)} />
        <Row label="Vertical rate" value={typeof ac.baro_rate === "number" ? `${ac.baro_rate} ft/min` : null} />
        <Row label="Track" value={typeof ac.track === "number" ? `${Math.round(ac.track)}°` : null} />
        <Row label="Position" value={ac.lat !== null ? `${ac.lat.toFixed(4)}, ${ac.lon.toFixed(4)}` : null} />
        <Row label="Operator" value={ac.operator} />
        <Row label="Route" value={details?.route || (details?.routeStatus === "loading" ? "loading…" : null)} />
        <Row label="Trace" value={details?.traceStatus} />
      </dl>
      <h3 className="mt-2 text-[12px] font-semibold">Where this comes from</h3>
      <dl className="text-[12px]">
        {replaySource && <Row label="Playback of" value={replaySource === "recording" ? "your recording" : "adsb.lol history"} />}
        <Row label="Reported by" value={ac.sources?.length ? ac.sources.map(feedLabel).join(", ") : null} />
        <Row label="Position type" value={ac.source_type ? `${POSITION_TYPES.find((t) => t.id === positionTypeOf(ac)).label} (${ac.source_type})` : null} />
        <Row label="Position age" value={formatAgeS(age)} />
        <Row label="Last position (UTC)" value={time} />
        {ac.identity_source && <Row label="Registration from" value={ac.identity_source} />}
        {ac.stale && <Row label="State" value="not in the latest answer" />}
      </dl>
      {ac.position_conflict && (
        <p className="mt-1 text-[11px] text-amber-200">The networks disagree on where this aircraft is. The newest position is shown.</p>
      )}
      <div className="mt-2 flex gap-1.5 text-[12px]">
        <button type="button" onClick={onFollow} aria-pressed={following} className={toggle(following)}>Follow</button>
        <button type="button" onClick={onIsolate} aria-pressed={isolating} className={toggle(isolating)}>Isolate</button>
      </div>
    </section>
  );
}
