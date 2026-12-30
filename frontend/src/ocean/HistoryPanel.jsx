import React, { useState } from "react";
import { Download, Trash2 } from "lucide-react";
import { oceanClient } from "@/api/oceanClient";
import { Credits, Rows, utc } from "@/ocean/oceanParts";
import { planImport } from "@/ocean/useOceanHistory";
import { FRESH_MINUTES } from "@/ocean/vesselModel";

const BUTTON = "inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-border bg-secondary px-2.5 text-xs text-foreground hover:text-primary disabled:opacity-60";
const FIELD = "min-h-9 w-full rounded-lg border border-border bg-card px-2 text-xs text-foreground";
const STATUS = { QUEUED: "Waiting", RUNNING: "Importing", FAILED: "Failed", CANCELLED: "Cancelled", INTERRUPTED: "Interrupted" };
const RANGE = { above: "Above every other day", below: "Below every other day" };

const megabytes = (bytes) => (bytes < 1e9 ? `${Math.round(bytes / 1e6)} MB` : `${(bytes / 1e9).toFixed(1)} GB`);
export const clock = (minute) => `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;

function DaySection({ history, summary }) {
  const { status, day, receipt, minute, view } = history;
  return (
    <section className="space-y-3" aria-label="Selected day">
      <label className="block space-y-1">
        <span className="font-semibold text-foreground">Imported day</span>
        <select className={FIELD} value={day} onChange={(event) => history.selectDay(event.target.value)}>
          {status.days.map((row) => <option key={row.day} value={row.day}>{row.day}</option>)}
        </select>
      </label>
      <label className="block space-y-1">
        <span className="flex justify-between"><span className="font-semibold text-foreground">Time</span><span className="font-mono text-foreground">{clock(minute)} UTC</span></span>
        <input type="range" min={0} max={1440} step={5} value={minute} aria-valuetext={`${clock(minute)} UTC`} onChange={(event) => history.selectMinute(Number(event.target.value))} className="w-full" />
      </label>
      <div className="grid grid-cols-3 gap-2 text-center">
        {[["Shown", summary.total], [`Heard ≤ ${FRESH_MINUTES} min`, summary.fresh], ["Under way", summary.moving]].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-border bg-card/60 px-1 py-2">
            <p className="text-lg font-bold tabular-nums text-foreground">{view ? value : "—"}</p>
            <p className="text-[10px] text-muted-foreground">{label}</p>
          </div>
        ))}
      </div>
      <p className="text-muted-foreground">
        Each vessel is at its last position that day up to this time. Faded marks were last heard more than {FRESH_MINUTES} minutes before it.
      </p>
      <Rows rows={[
        ["Vessels all day", receipt.vessels],
        ["Positions received", receipt.area_rows.toLocaleString("en-US")],
        [`Kept, one per ${receipt.thin_minutes} min`, receipt.kept_rows.toLocaleString("en-US")],
        ["Unusable rows in the file", receipt.rejected_rows],
        ["Imported", utc(receipt.imported_at)],
      ]} />
    </section>
  );
}

function CorridorSection({ corridors }) {
  const { baseline_days: others, min_baseline_days: needed } = corridors;
  return (
    <section className="space-y-2" aria-label="Vessels per corridor">
      <h3 className="font-semibold text-foreground">Different vessels per corridor, {corridors.day}</h3>
      <table className="w-full">
        <thead>
          <tr className="border-b border-border text-left text-[10px] uppercase tracking-wide text-muted-foreground">
            <th scope="col" className="py-1 font-semibold">Corridor</th>
            <th scope="col" className="py-1 text-right font-semibold">Vessels</th>
            <th scope="col" className="py-1 pl-2 text-right font-semibold">Average (range)</th>
          </tr>
        </thead>
        <tbody>
          {corridors.corridors.map((row) => (
            <tr key={row.corridor_id} className="border-b border-border/50 align-top">
              <th scope="row" className="py-1 text-left font-normal text-foreground">
                {row.name}
                {row.outside_range && <span className="block font-semibold text-amber-300">{RANGE[row.outside_range]}</span>}
              </th>
              <td className="py-1 text-right tabular-nums text-foreground">{row.vessels}</td>
              <td className="whitespace-nowrap py-1 pl-2 text-right tabular-nums text-muted-foreground">
                {others ? `${row.average.toFixed(1)} (${row.lowest}–${row.highest})` : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-muted-foreground">
        {others
          ? `The average and range come from ${others} other imported ${others === 1 ? "day" : "days"}.`
          : "Import more days to compare this one with."}
        {others < needed && ` A day is marked as unusual only with at least ${needed} other days.`}
        {" "}A vessel can count in more than one corridor.
      </p>
    </section>
  );
}

function ImportRow({ row, history }) {
  const percent = row.bytes_total ? Math.floor((100 * row.bytes_done) / row.bytes_total) : 0;
  const retry = () => history.run(() => oceanClient.importDays(row.day, row.day));
  return (
    <li className="space-y-1 rounded-lg border border-border bg-card/60 p-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-foreground">{row.day}</span>
        <span className="text-muted-foreground">{STATUS[row.status]}{row.status === "RUNNING" && ` ${percent} %`}</span>
      </div>
      {row.status === "RUNNING" && <progress className="h-1.5 w-full" max={100} value={percent} aria-label={`Import of ${row.day}`} />}
      {row.message && <p className="text-amber-300">{row.message}</p>}
      {!["QUEUED", "RUNNING"].includes(row.status) && (
        <button type="button" disabled={history.busy} onClick={retry} className="underline hover:text-primary disabled:opacity-60" aria-label={`Try ${row.day} again`}>Try again</button>
      )}
    </li>
  );
}

function ImportSection({ history }) {
  const { status, published, busy, importing } = history;
  const days = Object.keys(published.days).sort();
  const newest = days[days.length - 1] || "";
  const [range, setRange] = useState({ start: "", end: "" });
  const [removing, setRemoving] = useState(/** @type {string | null} */ (null));
  const start = range.start || newest;
  const end = range.end || newest;
  const plan = planImport(published.days, start, end, status.max_import_days);
  const again = status.days.filter((row) => row.day >= start && row.day <= end).length;
  const rows = status.imports.filter((row) => row.status !== "DONE");
  const importRange = () => history.run(() => oceanClient.importDays(start, end));
  const cancelImports = () => history.run(() => oceanClient.cancelImports());
  const removeDay = () => {
    const target = removing;
    setRemoving(null);
    history.run(() => oceanClient.removeDay(target));
  };
  return (
    <section className="space-y-3" aria-label="Import days from NOAA">
      <h3 className="font-semibold text-foreground">Import days from NOAA</h3>
      <div className="grid grid-cols-2 gap-2">
        {[["start", "First day", start], ["end", "Last day", end]].map(([key, label, value]) => (
          <label key={key} className="block space-y-1">
            <span className="text-muted-foreground">{label}</span>
            <input type="date" className={FIELD} value={value} min={`${status.first_year}-01-01`} max={newest || undefined} onChange={(event) => setRange((current) => ({ ...current, [key]: event.target.value }))} />
          </label>
        ))}
      </div>
      <p className="text-muted-foreground" role="status">
        {published.reason || (days.length === 0
          ? "Loading the list of published days…"
          : plan.problem || `${plan.days} ${plan.days === 1 ? "day" : "days"}, ${megabytes(plan.bytes)} to download. Only positions around Puerto Rico are kept.${again ? ` ${again} already imported and will be replaced.` : ""}`)}
      </p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={BUTTON} disabled={busy || Boolean(published.reason) || Boolean(plan.problem)} onClick={importRange}>
          <Download className="h-3.5 w-3.5" aria-hidden="true" />Import
        </button>
        {importing && <button type="button" className={BUTTON} disabled={busy} onClick={cancelImports}>Cancel imports</button>}
      </div>
      {history.actionError && <p role="alert" className="text-amber-300">{history.actionError}</p>}
      {rows.length > 0 && <ul className="space-y-2" aria-label="Imports">{rows.map((row) => <ImportRow key={row.day} row={row} history={history} />)}</ul>}
      {status.days.length > 0 && (
        <div className="space-y-1">
          <h3 className="font-semibold text-foreground">Stored days ({megabytes(status.storage_bytes)} used)</h3>
          <ul className="space-y-1" aria-label="Stored days">
            {status.days.map((row) => (
              <li key={row.day} className="flex min-h-8 items-center justify-between gap-2">
                <span className="text-foreground">{row.day}</span>
                {removing === row.day ? (
                  <span className="flex gap-3">
                    <button type="button" disabled={busy} className="font-semibold text-amber-300 underline" onClick={removeDay}>Remove {row.day}</button>
                    <button type="button" className="underline" onClick={() => setRemoving(null)}>Keep</button>
                  </span>
                ) : (
                  <button type="button" aria-label={`Remove ${row.day}…`} title="Remove" className="p-1.5 text-muted-foreground hover:text-primary" onClick={() => setRemoving(row.day)}>
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export function HistoryPanel({ history, summary }) {
  const { status, corridors, day } = history;
  if (!status) return <p className="text-xs text-muted-foreground">{history.error || "Loading stored days…"}</p>;
  return (
    <div className="space-y-5 text-xs">
      {day
        ? <DaySection history={history} summary={summary} />
        : <p className="text-foreground">No days are stored on this computer yet. Import one below to see it on the map.</p>}
      {day && corridors && <CorridorSection corridors={corridors} />}
      <ImportSection history={history} />
      <div className="text-muted-foreground">
        <p className="rounded-lg border border-border bg-card/60 p-2 text-foreground">{status.coverage_note} <strong>Not for navigation.</strong></p>
        <p className="mt-2 font-semibold text-foreground">Source</p>
        <Credits lines={status.source.attribution} />
        <p className="mt-1">NOAA publishes these files a few months late. They are stored on this computer and not exported.</p>
      </div>
    </div>
  );
}
