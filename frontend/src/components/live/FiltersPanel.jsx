import React from "react";
import Panel from "./Panel";
import { CATEGORIES, FEEDS, NO_FILTERS, POSITION_TYPES } from "@/live/filters";

const box = "rounded border border-white/20 bg-slate-900/70 px-1.5 py-0.5";

function Range({ label, unit, min, max, onChange }) {
  const field = (value, name, key) => (
    <input
      type="number" min={0} value={value ?? ""} placeholder={name}
      aria-label={`${label}, ${name}`}
      onChange={(event) => onChange(key, event.target.value)}
      className={`w-24 ${box}`}
    />
  );
  return (
    <fieldset>
      <legend className="text-slate-300">{label} ({unit})</legend>
      <div className="mt-1 flex items-center gap-2">{field(min, "minimum", "min")}<span aria-hidden="true">–</span>{field(max, "maximum", "max")}</div>
    </fieldset>
  );
}

function Choices({ label, options, chosen, onChange }) {
  return (
    <fieldset>
      <legend className="text-slate-300">{label}</legend>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
        {options.map((option) => (
          <label key={option.id} className="flex items-center gap-1">
            <input
              type="checkbox" className="accent-indigo-400" checked={chosen.includes(option.id)}
              onChange={(event) => onChange(event.target.checked ? [...chosen, option.id] : chosen.filter((id) => id !== option.id))}
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Select({ label, value, options, onChange }) {
  return (
    <label className="flex items-center justify-between gap-2">
      <span className="text-slate-300">{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)} className={box}>
        {options.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
      </select>
    </label>
  );
}

export default function FiltersPanel({ filters, onChange, shown, hidden, onDrawArea, onClose }) {
  const set = (patch) => onChange({ ...filters, ...patch });
  return (
    <Panel title="Filters" onClose={onClose}>
      <div className="space-y-3">
        <p className="flex items-center justify-between gap-2">
          <span>{shown} shown, {hidden} hidden</span>
          <button type="button" onClick={() => onChange({ ...NO_FILTERS })} className="rounded border border-white/20 px-2 py-0.5 hover:bg-white/10">Clear filters</button>
        </p>
        <label className="block">
          <span className="text-slate-300">Callsign, registration, type or operator</span>
          <input type="search" value={filters.text} maxLength={60} onChange={(event) => set({ text: event.target.value })} className={`mt-1 w-full ${box}`} />
        </label>
        <Range label="Altitude" unit="ft" min={filters.altMin} max={filters.altMax} onChange={(key, value) => set({ [key === "min" ? "altMin" : "altMax"]: value })} />
        <Range label="Ground speed" unit="kt" min={filters.speedMin} max={filters.speedMax} onChange={(key, value) => set({ [key === "min" ? "speedMin" : "speedMax"]: value })} />
        <Select label="Military" value={filters.military} options={[["any", "Shown"], ["only", "Only military"], ["hide", "Hidden"]]} onChange={(military) => set({ military })} />
        <Select label="On the ground" value={filters.ground} options={[["any", "Shown"], ["ground", "Only on the ground"], ["air", "Hidden"]]} onChange={(ground) => set({ ground })} />
        <Choices label="Aircraft" options={CATEGORIES} chosen={filters.categories} onChange={(categories) => set({ categories })} />
        <Choices label="Reported by" options={FEEDS} chosen={filters.feeds} onChange={(feeds) => set({ feeds })} />
        <Choices label="Position type" options={POSITION_TYPES} chosen={filters.positionTypes} onChange={(positionTypes) => set({ positionTypes })} />
        <div className="flex items-center justify-between gap-2">
          <span className="text-slate-300">{filters.area ? `Inside your area (${filters.area.length} corners)` : "Inside an area"}</span>
          <span className="flex gap-1.5">
            <button type="button" onClick={onDrawArea} className="rounded border border-white/20 px-2 py-0.5 hover:bg-white/10">{filters.area ? "Redraw area" : "Draw area"}</button>
            {filters.area && <button type="button" onClick={() => set({ area: null })} className="rounded border border-white/20 px-2 py-0.5 hover:bg-white/10">Remove area</button>}
          </span>
        </div>
        <p className="text-[11px] text-slate-400">An aircraft that does not report a value is hidden by a filter on that value. Selected aircraft always stay visible.</p>
      </div>
    </Panel>
  );
}

/** Shown over the map while the corners of an area are being placed. */
export function AreaDrawing({ count, onDone, onUndo, onCancel }) {
  const button = "rounded border border-white/25 px-2 py-1 hover:bg-white/10 disabled:opacity-40";
  return (
    <div role="group" aria-label="Draw an area" className="pointer-events-auto absolute left-1/2 top-24 z-40 flex w-max max-w-[95%] -translate-x-1/2 flex-wrap items-center gap-2 rounded-md border border-sky-300/50 bg-slate-900/90 px-3 py-2 text-[13px] text-slate-100">
      <span role="status">{count < 3 ? `Click the corners of the area on the map (${count} of at least 3)` : `${count} corners`}</span>
      <button type="button" className={button} disabled={count < 3} onClick={onDone}>Use area</button>
      <button type="button" className={button} disabled={!count} onClick={onUndo}>Undo corner</button>
      <button type="button" className={button} onClick={onCancel}>Cancel</button>
    </div>
  );
}
