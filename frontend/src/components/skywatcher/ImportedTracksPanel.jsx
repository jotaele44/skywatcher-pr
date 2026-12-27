import React from "react";
import { Link } from "react-router-dom";
import { Download, FileUp, Map as MapIcon, RefreshCw, Route } from "lucide-react";
import Panel from "@/components/skywatcher/Panel";
import StatusChip from "@/components/skywatcher/StatusChip";
import { federation } from "@/api/federationClient";
import { scrollRegion } from "@/lib/scrollRegion";
import {
  CANDIDATE_BASIS_LABELS,
  CANDIDATE_NOTE,
  CRS_BASIS_LABELS,
  TRACK_FILE_ACCEPT,
  bytesToBase64,
  candidateTone,
  describeImportError,
  isTrackFileName,
  receiptFor,
  rejectedReceipt,
  timeBasis,
  trackMapHref,
} from "@/lib/importedTracks";

// Flight Archive → Track files. Uploads CSV/KML/KMZ/GPX flight tracks to the
// server, which parses them, keeps the original bytes by SHA-256 and lists
// candidate links to Flight Archive corpus records (never identity bindings).
export default function ImportedTracksPanel() {
  const [imports, setImports] = React.useState([]);
  const [listState, setListState] = React.useState("loading");
  const [listError, setListError] = React.useState("");
  const [selectedId, setSelectedId] = React.useState(null);
  const [detail, setDetail] = React.useState(null);
  const [detailState, setDetailState] = React.useState("idle");
  const [detailError, setDetailError] = React.useState("");
  const [receipts, setReceipts] = React.useState([]);
  const [uploading, setUploading] = React.useState(false);
  const [refreshing, setRefreshing] = React.useState(false);
  const [refreshNote, setRefreshNote] = React.useState("");

  const loadList = React.useCallback(async () => {
    setListState("loading");
    setListError("");
    try {
      const rows = await federation.importedTracks.list();
      setImports(Array.isArray(rows) ? rows : []);
      setListState("ready");
    } catch (exc) {
      setListError(describeImportError(exc));
      setListState("error");
    }
  }, []);

  const loadDetail = React.useCallback(async (importId) => {
    setSelectedId(importId);
    setDetailState("loading");
    setDetailError("");
    try {
      setDetail(await federation.importedTracks.get(importId));
      setDetailState("ready");
    } catch (exc) {
      setDetail(null);
      setDetailError(describeImportError(exc));
      setDetailState("error");
    }
  }, []);

  React.useEffect(() => {
    loadList();
  }, [loadList]);

  const upload = async (filesLike) => {
    const files = [...(filesLike || [])];
    if (!files.length) return;
    setUploading(true);
    const next = [];
    let lastStored = null;
    for (const file of files) {
      if (!isTrackFileName(file.name)) {
        next.push({ file: file.name, ok: false, importId: null, duplicate: false, text: "Not a track file: use .csv, .kml, .kmz or .gpx." });
        continue;
      }
      try {
        const body = await federation.importedTracks.importFile({
          source_bytes_base64: bytesToBase64(await file.arrayBuffer()),
          source_filename: file.name,
        });
        next.push(receiptFor(file.name, body));
        lastStored = body.import_id;
      } catch (exc) {
        next.push(rejectedReceipt(file.name, exc));
      }
    }
    setReceipts(next);
    setUploading(false);
    await loadList();
    if (lastStored != null) await loadDetail(lastStored);
  };

  const recompute = async () => {
    setRefreshing(true);
    setRefreshNote("");
    try {
      const result = await federation.importedTracks.refreshCandidates();
      setRefreshNote(
        `Recomputed: ${result.candidates} candidate link(s) across ${result.tracks} track(s) in ${result.imports} import(s).`,
      );
      await loadList();
      if (selectedId != null) await loadDetail(selectedId);
    } catch (exc) {
      setRefreshNote(describeImportError(exc));
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="space-y-4">
      <Panel title="Import track files" icon={FileUp} action={null}>
        <div className="space-y-3">
          <input
            type="file"
            accept={TRACK_FILE_ACCEPT}
            multiple
            disabled={uploading}
            aria-label="Import track files (CSV, KML, KMZ or GPX)"
            onChange={(event) => {
              upload(event.target.files);
              event.target.value = "";
            }}
            className="block w-full text-xs text-muted-foreground file:mr-3 file:rounded-md file:border file:border-border file:bg-muted file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-foreground"
          />
          <p className="text-xs text-muted-foreground">
            The server parses each file, stores the original bytes by SHA-256 and draws its tracks on the shared map.
            A file that does not parse to at least one track of two or more points is refused and nothing is stored.
          </p>
          {uploading && <p className="text-xs text-muted-foreground">Importing…</p>}
          {receipts.length > 0 && (
            <ul aria-label="Import receipts" className="space-y-1">
              {receipts.map((receipt, index) => (
                <li
                  key={receipt.file + index}
                  className={"text-xs " + (receipt.ok ? "text-emerald-300" : "text-red-300")}
                >
                  <span className="font-semibold">{receipt.file}</span>: {receipt.text}
                </li>
              ))}
            </ul>
          )}
        </div>
      </Panel>

      <Panel
        title="Imported track files"
        icon={Route}
        action={
          <button
            type="button"
            onClick={recompute}
            disabled={refreshing || imports.length === 0}
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs font-semibold text-muted-foreground hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            {refreshing ? "Recomputing…" : "Recompute candidates"}
          </button>
        }
      >
        <p className="mb-3 text-xs text-muted-foreground">{CANDIDATE_NOTE}</p>
        {refreshNote && <p role="status" className="mb-3 text-xs text-muted-foreground">{refreshNote}</p>}
        {listState === "loading" && <p className="text-sm text-muted-foreground">Loading imported track files…</p>}
        {listState === "error" && (
          <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-red-300">
            <span>Imported track files could not be loaded: {listError}</span>
            <button type="button" onClick={loadList} className="rounded-md border border-border px-2 py-0.5 text-xs text-foreground">
              Retry
            </button>
          </div>
        )}
        {listState === "ready" && imports.length === 0 && (
          <p className="text-sm text-muted-foreground">No track files imported yet.</p>
        )}
        {listState === "ready" && imports.length > 0 && (
          <div {...scrollRegion("Imported track files")} className="max-h-56 space-y-1 overflow-auto">
            {imports.map((row) => (
              <button
                key={row.import_id}
                type="button"
                aria-pressed={selectedId === row.import_id}
                onClick={() => loadDetail(row.import_id)}
                className={"grid w-full grid-cols-[4rem_1fr_6rem_7rem_7rem] items-center gap-2 rounded-md border px-3 py-2 text-left text-xs hover:bg-muted/40 " + (
                  selectedId === row.import_id ? "border-primary/40 bg-primary/10" : "border-border bg-muted/20"
                )}
              >
                <span className="font-mono text-foreground">#{row.import_id}</span>
                <span className="truncate text-foreground">{row.source_filename}</span>
                <span className="font-mono uppercase text-muted-foreground">{row.format}</span>
                <span className="text-right font-mono text-muted-foreground">{row.track_count} track(s) · {row.point_count} pts</span>
                <span className="text-right font-mono text-muted-foreground">
                  {row.candidate_count} candidate(s){row.conflicting_count ? ` · ${row.conflicting_count} conflicting` : ""}
                </span>
              </button>
            ))}
          </div>
        )}
      </Panel>

      {detailState === "loading" && <p className="text-sm text-muted-foreground">Loading import #{selectedId}…</p>}
      {detailState === "error" && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-red-300">
          <span>Import #{selectedId} could not be loaded: {detailError}</span>
          <button type="button" onClick={() => loadDetail(selectedId)} className="rounded-md border border-border px-2 py-0.5 text-xs text-foreground">
            Retry
          </button>
        </div>
      )}
      {detailState === "ready" && detail && <ImportDetail detail={detail} />}
    </div>
  );
}

function ImportDetail({ detail }) {
  const source = detail.import || {};
  const tracks = detail.tracks || [];
  return (
    <Panel
      title={`Import #${source.import_id}: ${source.source_filename}`}
      icon={Route}
      action={
        <div className="flex flex-wrap gap-2">
          <a
            href={federation.importedTracks.sourceUrl(source.import_id)}
            download={source.source_filename}
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs font-semibold text-muted-foreground hover:text-foreground"
          >
            <Download className="h-3.5 w-3.5" /> Download original
          </a>
          <a
            href={federation.importedTracks.geojsonUrl(source.import_id)}
            download={`import-${source.import_id}.geojson`}
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs font-semibold text-muted-foreground hover:text-foreground"
          >
            <Download className="h-3.5 w-3.5" /> Download GeoJSON
          </a>
        </div>
      }
    >
      <dl aria-label="Import provenance" className="mb-4 grid gap-x-4 gap-y-2 text-xs sm:grid-cols-2 xl:grid-cols-4">
        <Fact label="SHA-256" value={source.source_sha256} mono wide />
        <Fact label="Size" value={`${source.source_size_bytes} bytes`} />
        <Fact label="Format" value={`${String(source.format || "").toUpperCase()} · ${source.manifestation}`} />
        <Fact label="Parser" value={source.parser_version} mono />
        <Fact label="CRS" value={`${source.crs} · ${CRS_BASIS_LABELS[source.crs_basis] || source.crs_basis}`} />
        <Fact label="Ingested" value={source.ingested_at} mono />
      </dl>
      {tracks.length === 0 ? (
        <p className="text-sm text-muted-foreground">This import holds no tracks.</p>
      ) : (
        <div {...scrollRegion("Imported tracks")} className="max-h-[52vh] overflow-auto rounded-lg border border-border">
          <table className="w-full text-sm">
            <caption className="sr-only">Tracks in import #{source.import_id}</caption>
            <thead>
              <tr className="sticky top-0 border-b border-border bg-secondary text-left text-[10px] uppercase tracking-wide text-muted-foreground">
                <th className="px-3 py-2">Track</th>
                <th className="px-3 py-2">Source identity</th>
                <th className="px-3 py-2">Time basis</th>
                <th className="px-3 py-2 text-right">Points</th>
                <th className="px-3 py-2">First UTC</th>
                <th className="px-3 py-2">Last UTC</th>
                <th className="px-3 py-2">Corpus candidates</th>
                <th className="px-3 py-2">Map</th>
              </tr>
            </thead>
            <tbody>
              {tracks.map((track) => {
                const basis = timeBasis(track.time_basis);
                return (
                  <tr key={track.track_id} className="border-b border-border/50 align-top">
                    <td className="px-3 py-2 font-mono text-xs text-foreground">
                      {track.track_index}{track.label_raw ? ` · ${track.label_raw}` : ""}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-foreground">
                      {[track.callsign_raw, track.registration_raw, track.icao24_raw, track.aircraft_type_raw].filter(Boolean).join(" · ") || "—"}
                      <div className="mt-1">
                        <StatusChip tone={track.identity_status === "SOURCE_IDENTITY_PRESENT" ? "ready" : "warn"} label={track.identity_status} icon={null} />
                      </div>
                    </td>
                    <td className="px-3 py-2"><StatusChip tone={basis.tone} label={basis.label} icon={null} /></td>
                    <td className="px-3 py-2 text-right font-mono text-xs">{track.point_count}</td>
                    <td className="px-3 py-2 font-mono text-xs text-muted-foreground">{track.first_time_utc || "—"}</td>
                    <td className="px-3 py-2 font-mono text-xs text-muted-foreground">{track.last_time_utc || "—"}</td>
                    <td className="px-3 py-2"><Candidates candidates={track.candidates || []} status={track.candidate_status} /></td>
                    <td className="px-3 py-2">
                      <Link
                        to={trackMapHref(track.track_id)}
                        className="inline-flex items-center gap-1 text-xs font-semibold text-primary hover:underline"
                      >
                        <MapIcon className="h-3.5 w-3.5" /> Open on map
                        <span className="sr-only"> (track {track.track_index})</span>
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <Diagnostics diagnostics={source.diagnostics} />
    </Panel>
  );
}

function Candidates({ candidates, status }) {
  if (!candidates.length) return <span className="text-xs text-muted-foreground">None</span>;
  return (
    <div className="space-y-1">
      <StatusChip tone={candidateTone(status)} label={status === "conflicting" ? "Conflicting candidates" : "Candidate link"} icon={null} />
      <ul className="space-y-0.5">
        {candidates.map((candidate) => (
          <li key={candidate.candidate_id} className="text-xs text-muted-foreground">
            <span className="font-mono text-foreground">{candidate.corpus_uid}</span>
            {" "}(snapshot #{candidate.snapshot_id}) · {CANDIDATE_BASIS_LABELS[candidate.basis] || candidate.basis}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Diagnostics({ diagnostics }) {
  if (!diagnostics || typeof diagnostics !== "object") return null;
  const entries = Object.entries(diagnostics);
  if (!entries.length) return null;
  return (
    <details className="mt-3 text-xs text-muted-foreground">
      <summary className="cursor-pointer font-semibold text-foreground">Parser diagnostics</summary>
      <pre className="mt-2 max-h-48 overflow-auto rounded-md border border-border bg-background/40 p-2 font-mono text-[11px]">
        {JSON.stringify(diagnostics, null, 2)}
      </pre>
    </details>
  );
}

function Fact({ label, value, mono = false, wide = false }) {
  return (
    <div className={wide ? "sm:col-span-2" : ""}>
      <dt className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</dt>
      <dd className={"break-all text-foreground " + (mono ? "font-mono" : "")}>{value ?? "—"}</dd>
    </div>
  );
}
