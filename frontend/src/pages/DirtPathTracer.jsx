import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Crop, Download, Footprints, ImageUp, Loader2, X } from "lucide-react";

import PageHeader from "@/components/skywatcher/PageHeader";
import { federation } from "@/api/federationClient";
import {
  INFERRED_COLOR,
  OBSERVED_COLOR,
  SELECTED_COLOR,
  clientToImage,
  confidenceBand,
  drawOverlay,
  formatPercent,
  normalizeRect,
  pointsAttr,
  roiString,
  sameRoi,
  summarize,
  traceFileName,
  visibleNodes,
  visiblePaths,
} from "@/lib/dirtPaths";

const MAX_UPLOAD_MB = 25;
const BAND_STYLE = {
  high: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  medium: "bg-amber-500/15 text-amber-200 ring-amber-500/30",
  low: "bg-secondary text-muted-foreground ring-border",
};

function errorText(error) {
  if (error?.status === 401 || error?.status === 403) {
    return "Tracing needs write access (a local network, or the PRII write token).";
  }
  const detail = error?.data?.detail;
  if (typeof detail === "string") return detail;
  return String(error?.message ?? error);
}

function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function ImageStage({ src, size, result, paths, nodes, selectedId, onSelect, showOverlay, roi, onRoi, drawing }) {
  const svgRef = useRef(null);
  const [drag, setDrag] = useState(null);
  const strokeWidth = Math.max(3, Math.round(Math.max(size.width, size.height) / 300));

  const point = (event) => clientToImage(event, svgRef.current.getBoundingClientRect(), size.width, size.height);
  const onPointerDown = (event) => {
    if (!drawing) return;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    const start = point(event);
    setDrag({ start, end: start });
  };
  const onPointerMove = (event) => drag && setDrag((prev) => ({ ...prev, end: point(event) }));
  const onPointerUp = () => {
    if (!drag) return;
    const rect = normalizeRect(drag.start, drag.end, size.width, size.height);
    setDrag(null);
    if (rect) onRoi(rect);
  };
  const live = drag ? normalizeRect(drag.start, drag.end, size.width, size.height, 1) : roi;

  return (
    <figure className="relative mx-auto w-fit max-w-full overflow-hidden rounded-lg border border-border bg-black">
      {/* Capped to the viewport so the whole image stays in view while a region is dragged. */}
      <img src={src} alt="Selected image" className="block max-h-[75vh] max-w-full select-none" draggable={false} />
      <svg
        ref={svgRef}
        role="img"
        aria-label="Traced dirt paths"
        viewBox={`0 0 ${size.width} ${size.height}`}
        preserveAspectRatio="none"
        className={`absolute inset-0 h-full w-full ${drawing ? "cursor-crosshair" : ""}`}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
      >
        {live ? (
          <rect
            data-testid="roi-rect"
            x={live[0]}
            y={live[1]}
            width={live[2] - live[0]}
            height={live[3] - live[1]}
            fill="rgba(56,189,248,0.08)"
            stroke={SELECTED_COLOR}
            strokeWidth={strokeWidth / 1.5}
            strokeDasharray={`${strokeWidth * 2} ${strokeWidth * 2}`}
          />
        ) : null}
        {result && showOverlay
          ? paths.map((path) => {
              const selected = path.path_id === selectedId;
              return (
                <g key={path.path_id} data-path-id={path.path_id}>
                  <polyline
                    points={pointsAttr(path.polyline_px)}
                    fill="none"
                    stroke={selected ? SELECTED_COLOR : OBSERVED_COLOR}
                    strokeWidth={selected ? strokeWidth * 1.6 : strokeWidth}
                    strokeLinejoin="round"
                    strokeLinecap="round"
                    className={drawing ? "pointer-events-none" : "cursor-pointer"}
                    onClick={() => onSelect(path.path_id)}
                  >
                    <title>{`${path.path_id} · confidence ${path.confidence.toFixed(2)}`}</title>
                  </polyline>
                  {path.inferred_spans_px.map(([a, b], index) => (
                    <line
                      key={index}
                      x1={a[0]}
                      y1={a[1]}
                      x2={b[0]}
                      y2={b[1]}
                      stroke={INFERRED_COLOR}
                      strokeWidth={strokeWidth}
                      strokeDasharray={`${strokeWidth * 2} ${strokeWidth * 1.5}`}
                      className="pointer-events-none"
                    />
                  ))}
                </g>
              );
            })
          : null}
        {result && showOverlay
          ? nodes.map((node) => (
              <circle
                key={node.node_id}
                cx={node.point_px[0]}
                cy={node.point_px[1]}
                r={strokeWidth * 1.5}
                fill={node.kind === "JUNCTION" ? "#ffffff" : OBSERVED_COLOR}
                stroke="#000"
                strokeWidth={1}
                className="pointer-events-none"
              />
            ))
          : null}
      </svg>
    </figure>
  );
}

function Legend() {
  const swatch = (color, dashed) => (
    <span
      className="inline-block h-0.5 w-5 align-middle"
      style={{ background: dashed ? `repeating-linear-gradient(90deg, ${color} 0 4px, transparent 4px 7px)` : color }}
    />
  );
  return (
    <p className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted-foreground">
      <span>{swatch(OBSERVED_COLOR)} observed track</span>
      <span>{swatch(INFERRED_COLOR, true)} bridged under canopy (inferred)</span>
      <span>
        <span className="inline-block h-2 w-2 rounded-full border border-black bg-white align-middle" /> junction
      </span>
      <span>{swatch(SELECTED_COLOR)} selected</span>
    </p>
  );
}

function PathDetail({ path }) {
  if (!path) return null;
  const signals = Object.entries(path.corridor_signals ?? {});
  return (
    <section aria-label="Path detail" className="space-y-2 rounded-lg border border-border bg-secondary/20 p-3 text-xs">
      <h3 className="text-sm font-semibold text-foreground">{path.path_id}</h3>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1 sm:grid-cols-3">
        {Object.entries(path.confidence_components).map(([name, value]) => (
          <div key={name}>
            <dt className="text-muted-foreground">{name.replace(/_/g, " ")}</dt>
            <dd className="font-mono text-foreground">{value.toFixed(2)}</dd>
          </div>
        ))}
      </dl>
      {signals.length ? (
        <>
          <h4 className="pt-1 font-semibold text-foreground">Linear-corridor signals</h4>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1 sm:grid-cols-3">
            {signals.map(([name, value]) => (
              <div key={name}>
                <dt className="text-muted-foreground">{name.replace(/_/g, " ").toLowerCase()}</dt>
                <dd className="font-mono text-foreground">{value.toFixed(2)}</dd>
              </div>
            ))}
          </dl>
        </>
      ) : null}
    </section>
  );
}

export default function DirtPathTracer() {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null); // { url, width, height }
  const [roi, setRoi] = useState(null);
  const [drawing, setDrawing] = useState(false);
  const [state, setState] = useState({ busy: false, error: "", result: null, tracedFile: null, tracedRoi: null });
  const [minConfidence, setMinConfidence] = useState(0);
  const [showOverlay, setShowOverlay] = useState(true);
  const [selectedId, setSelectedId] = useState(null);
  const [dragOver, setDragOver] = useState(false);

  useEffect(() => {
    if (!file) {
      setPreview(null);
      return undefined;
    }
    const url = URL.createObjectURL(file);
    let cancelled = false;
    const image = new Image();
    image.onload = () => !cancelled && setPreview({ url, width: image.naturalWidth, height: image.naturalHeight });
    image.onerror = () => {
      if (cancelled) return;
      setPreview(null);
      setState((prev) => ({ ...prev, error: "This browser cannot display that file. Try a PNG or JPEG." }));
    };
    image.src = url;
    return () => {
      cancelled = true;
      URL.revokeObjectURL(url);
    };
  }, [file]);

  const choose = useCallback((next) => {
    if (!next) return;
    if (!next.type.startsWith("image/") && !/\.(heic|heif|tiff?)$/i.test(next.name)) {
      setState((prev) => ({ ...prev, error: "Choose an image file (PNG, JPEG, WebP, TIFF or HEIC)." }));
      return;
    }
    if (next.size > MAX_UPLOAD_MB * 1024 * 1024) {
      setState((prev) => ({ ...prev, error: `That image is larger than ${MAX_UPLOAD_MB} MB.` }));
      return;
    }
    setFile(next);
    setRoi(null);
    setSelectedId(null);
    setState((prev) => ({ ...prev, error: "" }));
  }, []);

  const trace = async () => {
    if (!file || state.busy) return;
    setDrawing(false);
    setState((prev) => ({ ...prev, busy: true, error: "" }));
    const body = new FormData();
    body.set("file", file);
    if (roi) body.set("roi", roiString(roi));
    try {
      const result = await federation.satim.traceDirtPaths(body);
      setSelectedId(null);
      setState({ busy: false, error: "", result, tracedFile: file, tracedRoi: roi });
    } catch (error) {
      setState((prev) => ({ ...prev, busy: false, error: errorText(error) }));
    }
  };

  const result = state.result;
  const stale = Boolean(result) && (state.tracedFile !== file || !sameRoi(state.tracedRoi, roi));
  const shownPaths = useMemo(() => visiblePaths(result?.paths, minConfidence), [result, minConfidence]);
  const shownNodes = useMemo(() => visibleNodes(result?.nodes, shownPaths), [result, shownPaths]);
  const selected = shownPaths.find((path) => path.path_id === selectedId) ?? null;
  const summary = summarize(result);
  const overlayOn = !stale && showOverlay;

  const downloadJson = () => {
    const blob = new Blob([`${JSON.stringify(result, null, 2)}\n`], { type: "application/json" });
    saveBlob(blob, traceFileName(result.source.path, "json"));
  };
  const downloadOverlay = () => {
    const image = new Image();
    image.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      drawOverlay(canvas.getContext("2d"), image, shownPaths, shownNodes, { selectedId });
      canvas.toBlob((blob) => blob && saveBlob(blob, traceFileName(result.source.path, "png")), "image/png");
    };
    image.src = preview.url;
  };

  return (
    <div className="space-y-5 p-4 md:p-6">
      <PageHeader
        title="Dirt-Path Tracer"
        subtitle="SATIM: find and trace unpaved tracks among vegetation in aerial or satellite imagery"
        icon={Footprints}
        actions={null}
      />

      <section aria-label="Image" className="space-y-3 rounded-xl border border-border bg-card/70 p-4">
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragOver(false);
            choose(event.dataTransfer.files?.[0]);
          }}
          className={`flex flex-wrap items-center gap-3 rounded-lg border border-dashed p-3 text-sm ${dragOver ? "border-primary bg-primary/10" : "border-border"}`}
        >
          <ImageUp className="h-5 w-5 text-primary" />
          <label className="cursor-pointer font-semibold text-primary hover:underline">
            Choose image
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp,image/tiff,image/heic,image/heif,.heic,.heif"
              className="sr-only"
              aria-label="Image to trace"
              onChange={(event) => {
                choose(event.target.files?.[0]);
                event.target.value = "";
              }}
            />
          </label>
          <span className="text-muted-foreground">
            {file ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB` : `or drop one here (up to ${MAX_UPLOAD_MB} MB). The image is analysed and discarded; nothing is stored.`}
          </span>
        </div>

        {preview ? (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <button
              type="button"
              aria-pressed={drawing}
              onClick={() => setDrawing((value) => !value)}
              className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-semibold ${drawing ? "bg-sky-600/80 text-white" : "bg-secondary text-foreground"}`}
            >
              <Crop className="h-3.5 w-3.5" /> {drawing ? "Drag on the image…" : "Select region"}
            </button>
            {roi ? (
              <>
                <span className="font-mono text-muted-foreground" aria-label="Region">{`region ${roi[0]},${roi[1]} → ${roi[2]},${roi[3]}`}</span>
                <button type="button" onClick={() => setRoi(null)} className="inline-flex items-center gap-1 rounded-md bg-secondary px-2 py-1 text-foreground">
                  <X className="h-3 w-3" /> Clear region
                </button>
              </>
            ) : (
              <span className="text-muted-foreground">Optional: limit tracing to a region to leave out map labels and controls.</span>
            )}
            <button
              type="button"
              onClick={trace}
              disabled={state.busy}
              className="ml-auto inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-sm font-semibold text-primary-foreground disabled:opacity-60"
            >
              {state.busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Footprints className="h-4 w-4" />}
              {state.busy ? "Tracing…" : result && !stale ? "Trace again" : "Trace paths"}
            </button>
          </div>
        ) : null}

        {state.error ? (
          <p role="alert" className="flex items-center gap-2 text-xs text-amber-200">
            <AlertTriangle className="h-3.5 w-3.5" /> {state.error}
          </p>
        ) : null}
        {state.busy ? <p role="status" className="text-xs text-muted-foreground">Tracing dirt paths…</p> : null}
        {stale ? (
          <p role="status" className="text-xs text-amber-200">The result below is for a different image or region. Trace again to update it.</p>
        ) : null}

        {preview ? (
          <ImageStage
            src={preview.url}
            size={preview}
            result={stale ? null : result}
            paths={shownPaths}
            nodes={shownNodes}
            selectedId={selectedId}
            onSelect={setSelectedId}
            showOverlay={overlayOn}
            roi={roi}
            onRoi={(rect) => {
              setRoi(rect);
              setDrawing(false);
            }}
            drawing={drawing}
          />
        ) : (
          <p className="text-xs text-muted-foreground">No image yet. FR24 / Apple Maps screenshots and satellite tiles both work.</p>
        )}
        {result && !stale ? <Legend /> : null}
      </section>

      {result ? (
        <section aria-label="Trace results" className="space-y-3 rounded-xl border border-border bg-card/70 p-4">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <span>
              <strong className="text-foreground">{summary.pathCount}</strong> path candidates
            </span>
            <span>
              <strong className="text-foreground">{summary.highCount}</strong> high confidence
            </span>
            <span>
              <strong className="text-foreground">{summary.junctionCount}</strong> junctions
            </span>
            <span>
              <strong className="text-foreground">{summary.totalLength.toLocaleString()}</strong> px traced
            </span>
            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-200 ring-1 ring-amber-500/30">Review required</span>
            <div className="ml-auto flex gap-2">
              <button type="button" onClick={downloadJson} className="inline-flex items-center gap-1 rounded-md bg-secondary px-2.5 py-1 font-semibold text-foreground">
                <Download className="h-3.5 w-3.5" /> JSON
              </button>
              <button
                type="button"
                onClick={downloadOverlay}
                disabled={stale || !preview}
                className="inline-flex items-center gap-1 rounded-md bg-secondary px-2.5 py-1 font-semibold text-foreground disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" /> Overlay PNG
              </button>
            </div>
          </div>

          {result.paths.length ? (
            <>
              <div className="flex flex-wrap items-center gap-4 text-xs">
                <label className="flex items-center gap-2">
                  Minimum confidence
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.05"
                    value={minConfidence}
                    onChange={(event) => setMinConfidence(Number(event.target.value))}
                  />
                  <span className="w-8 font-mono">{minConfidence.toFixed(2)}</span>
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={showOverlay} onChange={(event) => setShowOverlay(event.target.checked)} />
                  Show overlay
                </label>
                <span className="text-muted-foreground">{`Showing ${shownPaths.length} of ${result.paths.length}`}</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <caption className="sr-only">Traced dirt-path candidates</caption>
                  <thead className="text-muted-foreground">
                    <tr>
                      <th className="px-2 py-1">Path</th>
                      <th className="px-2 py-1">Confidence</th>
                      <th className="px-2 py-1">Length px</th>
                      <th className="px-2 py-1">Width px</th>
                      <th className="px-2 py-1">Observed</th>
                      <th className="px-2 py-1">Sinuosity</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shownPaths.map((path) => {
                      const band = confidenceBand(path.confidence);
                      const active = path.path_id === selectedId;
                      return (
                        <tr key={path.path_id} aria-selected={active} className={active ? "bg-sky-500/10" : "hover:bg-secondary/30"}>
                          <td className="px-2 py-1">
                            <button type="button" onClick={() => setSelectedId(active ? null : path.path_id)} className="font-mono text-primary hover:underline">
                              {path.path_id}
                            </button>
                          </td>
                          <td className="px-2 py-1">
                            <span className={`rounded px-1.5 py-0.5 font-mono ring-1 ${BAND_STYLE[band]}`}>{path.confidence.toFixed(2)}</span>
                          </td>
                          <td className="px-2 py-1 font-mono">{Math.round(path.length_px)}</td>
                          <td className="px-2 py-1 font-mono">{path.mean_width_px.toFixed(1)}</td>
                          <td className="px-2 py-1 font-mono">{formatPercent(path.observed_fraction)}</td>
                          <td className="px-2 py-1 font-mono">{path.sinuosity == null ? "—" : path.sinuosity.toFixed(2)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <PathDetail path={selected} />
            </>
          ) : (
            <p className="text-sm text-muted-foreground">No dirt path was traced in this image. Tracks under closed canopy or in deep shadow are not visible to the tracer.</p>
          )}

          <details className="text-xs text-muted-foreground">
            <summary className="cursor-pointer text-foreground">Provenance and limitations</summary>
            <dl className="mt-2 grid gap-1 sm:grid-cols-2">
              <div>
                <dt className="inline">Method </dt>
                <dd className="inline font-mono">{result.method_version}</dd>
              </div>
              <div>
                <dt className="inline">Source </dt>
                <dd className="inline break-all font-mono">{`${result.source.path} · sha256 ${result.source.sha256.slice(0, 16)}…`}</dd>
              </div>
              <div>
                <dt className="inline">Image </dt>
                <dd className="inline font-mono">{`${result.image.width_px}×${result.image.height_px} (analysed at ${result.image.analysis_width_px}×${result.image.analysis_height_px})`}</dd>
              </div>
              <div>
                <dt className="inline">Region </dt>
                <dd className="inline font-mono">{result.roi_px ? result.roi_px.join(",") : "whole image"}</dd>
              </div>
            </dl>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              {result.limitations.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </details>
        </section>
      ) : null}
    </div>
  );
}
