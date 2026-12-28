import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Download, FileJson, ImageUp, Loader2, RotateCcw, ScanLine, X } from "lucide-react";

import MapPosition from "@/components/skywatcher/MapPosition";
import PageHeader from "@/components/skywatcher/PageHeader";
import { federation } from "@/api/federationClient";
import {
  STATE_META,
  cueLabel,
  exportBundle,
  historyText,
  panelText,
  rankAcross,
  replayBundle,
  siteTitle,
  trackText,
  utilityText,
  visibleFeatures,
} from "@/lib/sceneSweep";

const MAX_UPLOAD_MB = 25;
const MAX_IMAGES = 24;
const SELECTED = "#ffffff";

function errorText(error) {
  if (error?.status === 401 || error?.status === 403) {
    return "Sweeping needs write access (a local network, or the PRII write token).";
  }
  const detail = error?.data?.detail;
  return typeof detail === "string" ? detail : String(error?.message ?? error);
}

function saveJson(data, name) {
  const url = URL.createObjectURL(new Blob([`${JSON.stringify(data, null, 2)}\n`], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

// A click as image pixels, whatever size the image is drawn at.
function imagePixel(event) {
  const svg = event.currentTarget.ownerSVGElement;
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse());
  return { x: Math.round(point.x), y: Math.round(point.y) };
}

function Overlay({ item, features, selectedIds, onSelect, placing, onPlace }) {
  const { width_px: width, height_px: height, viewport_px: map } = item.response.report.screen;
  const stroke = Math.max(2, Math.round(width / 350));
  return (
    <svg
      role="img"
      aria-label="Features found in the image"
      viewBox={`0 ${map[1]} ${width} ${map[3] - map[1]}`}
      className="max-h-[75vh] w-full rounded-lg bg-black"
    >
      <image href={item.url} width={width} height={height} preserveAspectRatio="none" />
      {features.map((feature) => {
        const [x0, y0, x1, y1] = feature.box_px;
        const selected = selectedIds.has(feature.feature_id);
        const color = selected ? SELECTED : STATE_META[feature.state].color;
        const props = {
          fill: "transparent",
          stroke: color,
          strokeWidth: selected ? stroke * 2 : stroke,
          className: "cursor-pointer",
          onClick: () => onSelect(feature.feature_id),
        };
        return (
          <g key={feature.feature_id} data-feature-id={feature.feature_id}>
            {feature.path_px.length ? (
              <polyline
                {...props}
                points={feature.path_px.map((point) => point.join(",")).join(" ")}
                strokeDasharray={feature.partly_hidden ? `${stroke * 4} ${stroke * 3}` : undefined}
              />
            ) : (
              <rect {...props} x={x0} y={y0} width={x1 - x0} height={y1 - y0} />
            )}
            <title>{feature.label}</title>
          </g>
        );
      })}
      {(item.points ?? []).map((point, index) =>
        point.x === "" || point.y === "" ? null : (
          <g key={`point-${index + 1}`} data-control-point={index + 1} pointerEvents="none">
            <circle cx={point.x} cy={point.y} r={stroke * 4} fill="none" stroke="#f472b6" strokeWidth={stroke} />
            <circle cx={point.x} cy={point.y} r={stroke} fill="#f472b6" />
          </g>
        ),
      )}
      {placing !== null ? (
        <rect
          data-testid="place-point"
          x={map[0]}
          y={map[1]}
          width={map[2] - map[0]}
          height={map[3] - map[1]}
          fill="transparent"
          className="cursor-crosshair"
          onClick={(event) => onPlace(imagePixel(event))}
        />
      ) : null}
    </svg>
  );
}

function Facts({ title, items }) {
  if (!items.length) return null;
  return (
    <div>
      <h4 className="font-semibold text-foreground">{title}</h4>
      <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">
        {items.map((text) => (
          <li key={text}>{text}</li>
        ))}
      </ul>
    </div>
  );
}

function FeatureDetail({ feature, relations }) {
  const related = relations.filter((r) => [r.subject, r.object, r.via].includes(feature.feature_id));
  return (
    <section aria-label="Feature detail" className="space-y-2 rounded-lg border border-border bg-secondary/20 p-3 text-xs">
      <h3 className="text-sm font-semibold text-foreground">{feature.label}</h3>
      <p className="text-muted-foreground">
        {feature.element_name} · {STATE_META[feature.state].label} · clarity {feature.clarity.toLowerCase()}
        {feature.partly_hidden ? " · partly hidden or inferred" : ""}
      </p>
      <Facts title="What is visible" items={feature.visible_evidence} />
      <Facts title="Ordinary explanations" items={feature.ordinary_explanations} />
      <Facts title="Ruled out" items={feature.ruled_out} />
      <Facts title="Checks" items={feature.checks.map((c) => `${c.check.replace(/_/g, " ")}: ${c.status.replace(/_/g, " ").toLowerCase()}. ${c.detail}`)} />
      <Facts title="Relations" items={[...new Set(related.map((r) => `${cueLabel(r.relation)}: ${r.detail}`))]} />
      {feature.infrastructure ? (
        <Facts title="Utility records" items={[utilityText(feature.infrastructure)]} />
      ) : null}
      <Facts title="This never shows" items={feature.never_implies} />
    </section>
  );
}

export default function SceneSweep() {
  const [status, setStatus] = useState({ loading: true, error: "", value: null });
  const [items, setItems] = useState([]); // { id, file, url, phase, error, response, points }
  const [saved, setSaved] = useState(null);
  const [registration, setRegistration] = useState("");
  const [running, setRunning] = useState(false);
  const [notice, setNotice] = useState("");
  const [activeId, setActiveId] = useState(null);
  const [selectedIds, setSelectedIds] = useState(new Set());
  const [showRejected, setShowRejected] = useState(false);
  const [placing, setPlacing] = useState(null); // index of the control point the next click sets
  const nextId = useRef(1);
  const cancelled = useRef(false);
  const urls = useRef(new Set());
  const detailRef = useRef(null);

  useEffect(() => {
    let live = true;
    federation.satim
      .sceneSweepStatus()
      .then((value) => live && setStatus({ loading: false, error: "", value }))
      .catch((error) => live && setStatus({ loading: false, error: errorText(error), value: null }));
    const created = urls.current;
    return () => {
      live = false;
      cancelled.current = true;
      created.forEach((url) => URL.revokeObjectURL(url));
    };
  }, []);

  const modelReady = Boolean(status.value?.model.available);
  const canRun = items.length > 0 && !running && (modelReady || saved);
  const patch = (id, change) => setItems((prev) => prev.map((item) => (item.id === id ? { ...item, ...change } : item)));

  const addImages = (list) => {
    const files = [...(list ?? [])];
    const good = files.filter(
      (file) => (file.type.startsWith("image/") || /\.(heic|heif|tiff?)$/i.test(file.name)) && file.size <= MAX_UPLOAD_MB * 1024 * 1024,
    );
    const room = Math.max(0, MAX_IMAGES - items.length);
    const skipped = files.length - Math.min(good.length, room);
    setNotice(skipped ? `${skipped} file(s) skipped: images only, up to ${MAX_UPLOAD_MB} MB each and ${MAX_IMAGES} at a time.` : "");
    const added = good.slice(0, room).map((file) => {
      const url = URL.createObjectURL(file);
      urls.current.add(url);
      return { id: nextId.current++, file, url, phase: "waiting", error: "", response: null };
    });
    setItems((prev) => [...prev, ...added]);
  };

  // One request per image: progress is real, and one failure does not lose the rest.
  const run = async (targets) => {
    setRunning(true);
    cancelled.current = false;
    for (const item of targets) {
      if (cancelled.current) break;
      patch(item.id, { phase: "running", error: "" });
      const body = new FormData();
      body.set("file", item.file);
      if (saved) body.set("result", saved);
      if (registration.trim()) body.set("registration", registration.trim());
      try {
        const response = await federation.satim.sweepScene(body);
        patch(item.id, { phase: "done", response });
        setActiveId((current) => current ?? item.id);
      } catch (error) {
        patch(item.id, { phase: "failed", error: errorText(error) });
      }
    }
    setRunning(false);
  };

  // Replays this image's own saved result, so a new position never pays for another model call.
  const applyPosition = async (item, points) => {
    const body = new FormData();
    body.set("file", item.file);
    body.set("result", new File([JSON.stringify(item.response.saved_result)], "replay.json", { type: "application/json" }));
    if (registration.trim()) body.set("registration", registration.trim());
    if (points) body.set("control_points", JSON.stringify(points));
    try {
      const response = await federation.satim.sweepScene(body);
      patch(item.id, points ? { response } : { response, points: null });
      setPlacing(null);
      return "";
    } catch (error) {
      return errorText(error);
    }
  };

  const sites = useMemo(() => rankAcross(items), [items]);
  const active = items.find((item) => item.id === activeId && item.response) ?? null;
  const report = active?.response.report ?? null;
  const features = report ? visibleFeatures(report.features, showRejected) : [];
  const detail = selectedIds.size ? features.find((feature) => selectedIds.has(feature.feature_id)) : null;
  const pending = items.filter((item) => item.phase !== "done");
  const doneCount = items.length - pending.length;

  const open = (itemId, ids = []) => {
    setActiveId(itemId);
    setPlacing(null);
    setSelectedIds(new Set(ids));
    // The detail section sits below the lists; wait until it shows the new image.
    setTimeout(() => detailRef.current?.scrollIntoView?.({ block: "start" }), 0);
  };

  return (
    <div className="space-y-5 p-4 md:p-6">
      <PageHeader
        title="Scene Sweep"
        subtitle="Finds notable ground features in map screenshots without being told what to look for"
        icon={ScanLine}
        actions={null}
      />

      <section aria-label="Images" className="space-y-3 rounded-xl border border-border bg-card/70 p-4">
        {status.loading ? <p className="text-xs text-muted-foreground">Checking the vision model…</p> : null}
        {status.error ? <p role="alert" className="text-xs text-amber-200">{status.error}</p> : null}
        {status.value ? (
          <p className="flex items-start gap-2 text-xs text-muted-foreground" data-testid="sweep-mode">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-200" />
            {saved
              ? "Using a saved result. Nothing is sent to a model provider."
              : modelReady
                ? "The map area and flight panel of each image are sent to the configured AI model provider, and each image costs money. Nothing is stored in Skywatcher."
                : `No vision model is configured on this server (missing: ${status.value.model.missing.join(", ")}). You can still open a saved result.`}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-md bg-secondary px-3 py-1.5 font-semibold text-foreground">
            <ImageUp className="h-4 w-4" /> Add images
            <input
              type="file"
              multiple
              accept="image/*,.heic,.heif"
              aria-label="Images to sweep"
              className="sr-only"
              disabled={running}
              onChange={(event) => {
                addImages(event.target.files);
                event.target.value = "";
              }}
            />
          </label>
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-md bg-secondary px-3 py-1.5 text-foreground">
            <FileJson className="h-4 w-4" /> {saved ? saved.name : "Open saved result"}
            <input
              type="file"
              accept="application/json,.json"
              aria-label="Saved sweep result"
              className="sr-only"
              disabled={running}
              onChange={(event) => {
                setSaved(event.target.files?.[0] ?? null);
                event.target.value = "";
              }}
            />
          </label>
          {saved ? (
            <button type="button" disabled={running} onClick={() => setSaved(null)} className="inline-flex items-center gap-1 text-xs text-muted-foreground">
              <X className="h-3 w-3" /> Clear saved result
            </button>
          ) : null}
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            Aircraft registration (optional)
            <input
              value={registration}
              onChange={(event) => setRegistration(event.target.value)}
              placeholder="read from panel"
              maxLength={10}
              className="w-32 rounded-md border border-border bg-background px-2 py-1 text-foreground"
            />
          </label>
          <button
            type="button"
            disabled={!canRun || !pending.length}
            onClick={() => run(pending)}
            className="ml-auto inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 font-semibold text-primary-foreground disabled:opacity-60"
          >
            {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <ScanLine className="h-4 w-4" />}
            {running ? `Sweeping ${doneCount + 1} of ${items.length}…` : items.length && !pending.length ? "All images swept" : pending.length === 1 ? "Sweep 1 image" : `Sweep ${pending.length} images`}
          </button>
          {running ? (
            <button type="button" onClick={() => { cancelled.current = true; }} className="rounded-md bg-secondary px-3 py-1.5 text-foreground">
              Stop after this image
            </button>
          ) : null}
        </div>
        {notice ? <p role="status" className="text-xs text-amber-200">{notice}</p> : null}

        {items.length ? (
          <ul aria-label="Image queue" className="divide-y divide-border text-xs">
            {items.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-2 py-1.5">
                <button
                  type="button"
                  disabled={!item.response}
                  aria-pressed={item.id === activeId}
                  onClick={() => open(item.id)}
                  className={`truncate font-semibold ${item.id === activeId ? "text-primary" : "text-foreground"} disabled:font-normal`}
                >
                  {item.file.name}
                </button>
                <span className="text-muted-foreground">
                  {item.phase === "done"
                    ? `${item.response.report.features.length} candidates${item.response.replayed ? " (saved result)" : ""}`
                    : item.phase}
                </span>
                {item.error ? <span role="alert" className="text-amber-200">{item.error}</span> : null}
                {item.phase === "failed" && !running ? (
                  <button type="button" onClick={() => run([item])} className="inline-flex items-center gap-1 text-primary">
                    <RotateCcw className="h-3 w-3" /> Retry
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">No images yet. FR24 or map-app screenshots and satellite tiles all work.</p>
        )}
      </section>

      {doneCount ? (
        <section aria-label="Sites to review" className="space-y-3 rounded-xl border border-border bg-card/70 p-4">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-sm font-semibold text-foreground">Sites to review first</h2>
            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-xs text-amber-200 ring-1 ring-amber-500/30">Review required</span>
            <button type="button" onClick={() => saveJson(exportBundle(items), "scene-sweep.export.json")} className="ml-auto inline-flex items-center gap-1 rounded-md bg-secondary px-2.5 py-1 text-xs font-semibold text-foreground">
              <Download className="h-3.5 w-3.5" /> Export (homes redacted)
            </button>
            <button type="button" onClick={() => saveJson(replayBundle(items), "scene-sweep.private-replay.json")} className="inline-flex items-center gap-1 rounded-md bg-secondary px-2.5 py-1 text-xs text-foreground">
              <Download className="h-3.5 w-3.5" /> Replay file (private, not redacted)
            </button>
          </div>
          <p className="text-xs text-muted-foreground">
            The score orders sites by how much there is to look at. It is not a probability and says nothing about purpose. A flight track alone adds zero.
          </p>
          {sites.length ? (
            <ol className="space-y-2">
              {sites.map((site) => {
                const owner = items.find((item) => item.id === site.itemId);
                return (
                  <li key={`${site.itemId}-${site.site_id}`}>
                    <button
                      type="button"
                      onClick={() => open(site.itemId, site.feature_ids)}
                      className="w-full rounded-lg border border-border bg-secondary/20 p-2 text-left text-xs hover:border-primary"
                    >
                      <span className="flex flex-wrap items-baseline gap-2">
                        <strong className="font-mono text-sm text-primary">{site.salience}</strong>
                        <span className="text-sm font-semibold text-foreground">{siteTitle(site, owner.response.report.features)}</span>
                        <span className="text-muted-foreground">{site.fileName}</span>
                      </span>
                      <span className="mt-1 flex flex-wrap gap-1">
                        {site.cues.map((cue) => (
                          <span key={cue.cue} className="rounded bg-secondary px-1.5 py-0.5 text-muted-foreground">
                            {cueLabel(cue.cue)} +{cue.weight}
                          </span>
                        ))}
                      </span>
                      <span className="mt-1 block text-muted-foreground">{trackText(site.flight_track)}</span>
                    </button>
                  </li>
                );
              })}
            </ol>
          ) : (
            <p className="text-xs text-muted-foreground">Nothing scored. That is not evidence that nothing is there.</p>
          )}
        </section>
      ) : null}

      {report ? (
        <section ref={detailRef} aria-label="Image detail" className="scroll-mt-16 space-y-3 rounded-xl border border-border bg-card/70 p-4">
          <h2 className="text-sm font-semibold text-foreground">{active.file.name}</h2>
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="space-y-2">
              <Overlay
                item={active}
                features={features}
                selectedIds={selectedIds}
                onSelect={(id) => setSelectedIds(new Set([id]))}
                placing={placing}
                onPlace={(pixel) => {
                  const rows = active.points ?? [{ x: "", y: "", place: "" }, { x: "", y: "", place: "" }];
                  patch(active.id, { points: rows.map((row, index) => (index === placing ? { ...row, ...pixel } : row)) });
                  setPlacing(null);
                }}
              />
              <p className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
                {Object.entries(STATE_META).map(([key, meta]) => (
                  <span key={key} className="inline-flex items-center gap-1">
                    <span className="inline-block h-2 w-2" style={{ background: meta.color }} /> {meta.label}
                  </span>
                ))}
                <span>dashed: partly inferred</span>
              </p>
            </div>
            <div className="space-y-3 text-xs">
              <div aria-label="Flight context" role="group" className="space-y-1 rounded-lg border border-border bg-secondary/20 p-3">
                <h3 className="text-sm font-semibold text-foreground">Flight context</h3>
                {report.panel.reading ? (
                  <p className={report.panel.applies_to_visible_ground ? "text-foreground" : "text-amber-200"}>
                    Panel: {panelText(report.panel)}. {report.panel.reason}
                  </p>
                ) : (
                  <p className="text-muted-foreground">No panel reading in this image.</p>
                )}
                <p className="text-foreground">{historyText(report.aircraft_history)}</p>
                {report.aircraft_history.note ? <p className="text-muted-foreground">{report.aircraft_history.note}</p> : null}
                <p className="text-muted-foreground">{report.track_note}</p>
              </div>
              <MapPosition
                key={active.id}
                report={report}
                points={active.points}
                onPoints={(points) => patch(active.id, { points })}
                placing={placing}
                onPlacing={setPlacing}
                onApply={(points) => applyPosition(active, points)}
              />
              {detail ? <FeatureDetail feature={detail} relations={report.relations} /> : null}
              <label className="flex items-center gap-2 text-muted-foreground">
                <input type="checkbox" checked={showRejected} onChange={(event) => setShowRejected(event.target.checked)} />
                Show rejected ({report.features.filter((f) => f.state === "REJECTED_BY_CHECK").length})
              </label>
              <ul aria-label="Features" className="max-h-96 divide-y divide-border overflow-y-auto">
                {features.map((feature) => (
                  <li key={feature.feature_id}>
                    <button
                      type="button"
                      aria-pressed={selectedIds.has(feature.feature_id)}
                      onClick={() => setSelectedIds(new Set([feature.feature_id]))}
                      className={`flex w-full items-center gap-2 py-1.5 text-left ${selectedIds.has(feature.feature_id) ? "text-primary" : "text-foreground"}`}
                    >
                      <span className="h-2 w-2 shrink-0" style={{ background: STATE_META[feature.state].color }} />
                      <span className="flex-1">{feature.label}</span>
                      <span className="text-muted-foreground">{feature.element_name}</span>
                    </button>
                  </li>
                ))}
              </ul>
              <Facts title="Limits" items={report.limitations} />
              <p className="text-muted-foreground">
                {report.runner.model ? `Model ${report.runner.model}` : "Runner not recorded"}
                {report.runner.usage ? ` · ${report.runner.usage.input_tokens ?? 0} input and ${report.runner.usage.output_tokens ?? 0} output tokens` : ""}
                {` · ${report.versions.sweep}`}
              </p>
            </div>
          </div>
        </section>
      ) : null}
    </div>
  );
}
