import React, { useState } from "react";
import { MapPin } from "lucide-react";

import { controlPoints, utilityText } from "@/lib/sceneSweep";

const EMPTY = { x: "", y: "", place: "" };
const field = "rounded-md border border-border bg-background px-2 py-1 text-foreground";

// Two points a person recognises put the whole image on the map. They stay in this page:
// the server uses them for one request, and no download contains them.
export default function MapPosition({ report, points, onPoints, placing, onPlacing, onApply }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const rows = points ?? [EMPTY, EMPTY];
  const ready = controlPoints(rows);
  const set = report.map_position.status !== "NOT_SET";
  const checked = report.features.filter((f) => f.infrastructure && f.state !== "REJECTED_BY_CHECK");

  const apply = async (value) => {
    setBusy(true);
    setError("");
    setError(await onApply(value));
    setBusy(false);
  };
  const edit = (index, change) => onPoints(rows.map((row, i) => (i === index ? { ...row, ...change } : row)));

  return (
    <div role="group" aria-label="Map position" className="space-y-2 rounded-lg border border-border bg-secondary/20 p-3">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
        <MapPin className="h-3.5 w-3.5" /> Map position
      </h3>
      <p className="text-muted-foreground">
        {set
          ? `Set from your two points: ${report.map_position.metres_per_px} m per pixel. The points agree to about ${report.map_position.point_error_m} m. Places far from them are less exact.`
          : "Not set. Pick two places you recognise, far apart, and enter their coordinates to compare what was found with utility records. No model is called."}
      </p>
      {rows.map((row, index) => (
        <div key={index} role="group" aria-label={`Point ${index + 1}`} className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            aria-pressed={placing === index}
            onClick={() => onPlacing(placing === index ? null : index)}
            className={`rounded-md px-2 py-1 font-semibold ${placing === index ? "bg-primary text-primary-foreground" : "bg-secondary text-foreground"}`}
          >
            {placing === index ? "Click the image…" : `Pick point ${index + 1}`}
          </button>
          {["x", "y"].map((axis) => (
            <input
              key={axis}
              type="number"
              aria-label={`Point ${index + 1} ${axis} pixel`}
              placeholder={axis}
              value={row[axis]}
              onChange={(event) => edit(index, { [axis]: event.target.value })}
              className={`${field} w-20`}
            />
          ))}
          <input
            aria-label={`Point ${index + 1} coordinates`}
            placeholder="latitude, longitude"
            value={row.place}
            onChange={(event) => edit(index, { place: event.target.value })}
            className={`${field} min-w-44 flex-1`}
          />
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={!ready || busy}
          onClick={() => apply(ready)}
          className="rounded-md bg-primary px-2.5 py-1 font-semibold text-primary-foreground disabled:opacity-60"
        >
          {busy ? "Checking…" : "Apply position"}
        </button>
        {set ? (
          <button type="button" disabled={busy} onClick={() => apply(null)} className="rounded-md bg-secondary px-2.5 py-1 text-foreground">
            Remove position
          </button>
        ) : null}
      </div>
      {error ? <p role="alert" className="text-amber-200">{error}</p> : null}
      {set ? (
        <ul aria-label="Utility record results" className="list-disc space-y-0.5 pl-4 text-foreground">
          {checked.length ? (
            checked.map((f) => <li key={f.feature_id}>{`${f.label}: ${utilityText(f.infrastructure)}`}</li>)
          ) : (
            <li>Nothing found here has a utility record type to compare with.</li>
          )}
        </ul>
      ) : null}
    </div>
  );
}
