import React, { useMemo, useState } from "react";
import {
  altitudeColor, callsignOf, formatAltitude, formatDistanceNm, formatSpeed, sortAircraft,
} from "@/live/aircraftModel";
import { creditsOf } from "@/live/sourcesModel";

const COLUMNS = [
  { id: "flight", label: "Callsign" },
  { id: "type", label: "Type" },
  { id: "squawk", label: "Sqk" },
  { id: "altitude", label: "Alt" },
  { id: "speed", label: "Spd" },
  { id: "distance", label: "Dist" },
  { id: "track", label: "Hdg" },
];

export default function AircraftSidebar({ aircraft, selected, units, onSelect, feed, mode, replaySource = null, card = null }) {
  const [sort, setSort] = useState({ column: "distance", direction: "asc" });
  const rows = useMemo(() => sortAircraft(aircraft, sort.column, sort.direction), [aircraft, sort]);
  const credits = creditsOf(feed?.source, mode, replaySource);
  const toggleSort = (column) => setSort((current) => ({
    column,
    direction: current.column === column && current.direction === "asc" ? "desc" : "asc",
  }));

  return (
    <aside aria-label="Aircraft list" className="flex h-full w-full flex-col bg-[#1b2130] text-slate-100 md:w-[380px] md:border-l md:border-white/10">
      <header className="border-b border-white/10 px-3 py-2">
        <p className="text-sm font-bold">{mode === "replay" ? "Replay" : "Live"} aircraft in view: {aircraft.length}</p>
        <p className="text-[11px] text-slate-400">
          Data:{" "}
          {credits.length ? credits.map((credit, index) => (
            <React.Fragment key={credit.url}>{index > 0 && ", "}<a href={credit.url} target="_blank" rel="noreferrer" className="underline decoration-white/30 hover:decoration-white">{credit.label}</a></React.Fragment>
          )) : "none in view"}
          {feed?.fetchedAt ? ` · updated ${feed.fetchedAt.slice(11, 19)}Z` : ""}
        </p>
      </header>
      {card && <div className="max-h-[60%] overflow-y-auto border-b border-white/10 p-3 scrollbar-thin">{card}</div>}
      {selected.size > 1 && <p className="border-b border-white/10 px-3 py-1 text-[11px] text-slate-400">{selected.size} aircraft selected</p>}
      <div className="min-h-0 flex-1 overflow-auto scrollbar-thin">
        <table className="w-full text-[12px]">
          <thead className="sticky top-0 bg-[#283048] text-left">
            <tr>
              {COLUMNS.map((column) => (
                <th key={column.id} className="px-1.5 py-1 font-semibold">
                  <button type="button" onClick={() => toggleSort(column.id)} className="hover:underline" aria-label={`Sort by ${column.label}`}>
                    {column.label}{sort.column === column.id ? (sort.direction === "asc" ? " ▲" : " ▼") : ""}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((ac) => (
              <tr
                key={ac.hex}
                onClick={(event) => onSelect(ac.hex, { additive: event.ctrlKey || event.metaKey })}
                className={`cursor-pointer border-b border-white/5 ${selected.has(ac.hex) ? "bg-indigo-500/30" : "hover:bg-white/5"} ${ac.stale ? "opacity-60" : ""}`}
              >
                <td className="px-1.5 py-0.5 font-mono">
                  <span className="mr-1 inline-block h-2 w-2 rounded-full align-middle" style={{ background: altitudeColor(ac.alt_baro) }} />
                  {callsignOf(ac)}
                </td>
                <td className="px-1.5 py-0.5">{ac.type || ""}</td>
                <td className={`px-1.5 py-0.5 font-mono ${["7500", "7600", "7700"].includes(ac.squawk) ? "text-red-400" : ""}`}>{ac.squawk || ""}</td>
                <td className="px-1.5 py-0.5 text-right font-mono">{ac.alt_baro === "ground" ? "GND" : typeof ac.alt_baro === "number" ? formatAltitude(ac.alt_baro, units).replace(/ (ft|m)$/, "") : ""}</td>
                <td className="px-1.5 py-0.5 text-right font-mono">{typeof ac.gs === "number" ? formatSpeed(ac.gs, units).split(" ")[0] : ""}</td>
                <td className="px-1.5 py-0.5 text-right font-mono">{typeof ac.distance_nm === "number" ? formatDistanceNm(ac.distance_nm, units).split(" ")[0] : ""}</td>
                <td className="px-1.5 py-0.5 text-right font-mono">{typeof ac.track === "number" ? Math.round(ac.track) : ""}</td>
              </tr>
            ))}
            {!rows.length && (
              <tr><td colSpan={COLUMNS.length} className="px-3 py-4 text-center text-slate-400">{feed?.status === "upstream_unavailable" ? `Feed unavailable: ${feed.reason}` : "No aircraft in view."}</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </aside>
  );
}
