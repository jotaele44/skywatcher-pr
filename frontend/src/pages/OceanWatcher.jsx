import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Anchor, Info, LocateFixed, Maximize, RefreshCw, Route as RouteIcon, Ship, Table2 } from "lucide-react";
import { maplibregl } from "@/map/maplibre";
import { oceanClient } from "@/api/oceanClient";
import MapViewFrame from "@/components/overlay/MapViewFrame";
import EmptyState from "@/components/skywatcher/EmptyState";
import { FilterSelect, SearchInput, Toolbar } from "@/components/skywatcher/Toolbar";
import { useMapView } from "@/map/SharedMap";
import { scrollRegion } from "@/lib/scrollRegion";
import { VesselLayers } from "@/ocean/vesselLayers";
import {
  FRESH_MINUTES, VESSEL_CLASSES, ageMinutes, filterVessels, formatAge, formatBearing, formatMetres, formatSpeed,
  isMoving, navStatusLabel, summarize, trackCollection, vesselClass, vesselCollection, vesselName,
} from "@/ocean/vesselModel";

export const POLL_MS = 60_000;
const NO_VESSELS = [];
const TRACK_HOURS = [6, 24, 72, 168];
const CLASS_OPTIONS = [{ value: "all", label: "All vessel types" }, ...VESSEL_CLASSES.map(({ id, label }) => ({ value: id, label }))];
const ACTIVITY_OPTIONS = [
  { value: "all", label: "Any last known position" },
  { value: "fresh", label: `Heard in the last ${FRESH_MINUTES} min` },
  { value: "moving", label: "Under way now" },
];

const utc = (value) => (value ? `${value.slice(0, 10)} ${value.slice(11, 16)} UTC` : "—");

function Rows({ rows }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
      {rows.map(([label, value]) => (
        <React.Fragment key={label}>
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="break-words text-right text-foreground">{value ?? "—"}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

// The credit lines are plain text from the source, with the link in brackets.
function Credits({ lines }) {
  return (
    <ul className="space-y-1">
      {lines.map((line) => {
        const link = /^(.*?)\s*\((https:\/\/[^\s)]+)\)(.*)$/.exec(line);
        return (
          <li key={line}>
            {link ? <><a className="underline hover:text-primary" href={link[2]} target="_blank" rel="noreferrer">{link[1]}</a>{link[3]}</> : line}
          </li>
        );
      })}
    </ul>
  );
}

function FeedPanel({ feed, summary, nowMs }) {
  const { latest, shown } = feed;
  return (
    <div className="space-y-3 text-xs">
      <div className="grid grid-cols-3 gap-2 text-center">
        {[["Shown", summary.total], [`Heard ≤ ${FRESH_MINUTES} min`, summary.fresh], ["Under way", summary.moving]].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-border bg-card/60 px-1 py-2">
            <p className="text-lg font-bold tabular-nums text-foreground">{shown ? value : "—"}</p>
            <p className="text-[10px] text-muted-foreground">{label}</p>
          </div>
        ))}
      </div>
      <ul className="space-y-1" aria-label="Vessel types">
        {summary.byClass.map((entry) => (
          <li key={entry.id} className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: entry.color }} aria-hidden="true" />
            <span className="flex-1 text-foreground">{entry.label}</span>
            <span className="tabular-nums text-muted-foreground">{entry.count}</span>
          </li>
        ))}
      </ul>
      <p className="text-muted-foreground">
        Arrows are vessels under way. Dots are stationary or have no reported direction. Faded marks are positions
        older than {FRESH_MINUTES} minutes.
      </p>
      <Rows rows={[
        ["Fetched", shown ? `${utc(shown.fetched_at_utc)} (${formatAge(ageMinutes({ observed_at: shown.fetched_at_utc }, nowMs))} ago)` : null],
        ["Unusable reports", shown ? shown.rejected : null],
      ]} />
      <p className="rounded-lg border border-border bg-card/60 p-2 text-foreground">
        Only vessels that transmit AIS and were received appear here. A vessel that is not shown may still be there.
        <strong> Not for navigation.</strong>
      </p>
      <div className="text-muted-foreground">
        <p className="font-semibold text-foreground">Source</p>
        <Credits lines={(shown || latest)?.source?.attribution || ["Open Waters AIS (https://openwaters.io/ais/)"]} />
        <p className="mt-1">Free for non-commercial use. Positions are not stored or exported.</p>
      </div>
    </div>
  );
}

function VesselPanel({ vessel, missing, nowMs, track, hours, onHours, onShowTrack, onHideTrack, onCenter }) {
  if (!vessel) {
    return (
      <p className="text-xs text-muted-foreground">
        {missing ? "This vessel is no longer in the latest positions." : "Select a vessel on the map or in the list."}
      </p>
    );
  }
  const age = ageMinutes(vessel, nowMs);
  return (
    <div className="space-y-3">
      <div>
        <p className="font-semibold text-foreground">{vesselName(vessel)}</p>
        <p className="text-xs text-muted-foreground">{vesselClass(vessel.ship_type).label}</p>
      </div>
      <Rows rows={[
        ["Last heard", `${formatAge(age)} ago`],
        ["Reported at", utc(vessel.observed_at)],
        ["Speed", formatSpeed(vessel.sog_kn)],
        ["Course", formatBearing(vessel.cog_deg)],
        ["Heading", formatBearing(vessel.heading_deg)],
        ["Status (set by crew)", navStatusLabel(vessel.nav_status)],
        ["Destination (set by crew)", vessel.destination],
        ["MMSI", vessel.mmsi],
        ["IMO", vessel.imo],
        ["Call sign", vessel.call_sign],
        ["Flag", vessel.flag],
        ["Length", formatMetres(vessel.length_m)],
        ["Beam", formatMetres(vessel.beam_m)],
        ["Draught", formatMetres(vessel.draught_m, 1)],
        ["Position", `${vessel.lat.toFixed(4)}, ${vessel.lon.toFixed(4)}`],
      ]} />
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={onCenter} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-border bg-secondary px-2.5 text-xs text-foreground hover:text-primary">
          <LocateFixed className="h-3.5 w-3.5" aria-hidden="true" />Center
        </button>
        <button type="button" disabled={track.status === "loading"} onClick={onShowTrack} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-border bg-secondary px-2.5 text-xs text-foreground hover:text-primary disabled:opacity-60">
          <RouteIcon className="h-3.5 w-3.5" aria-hidden="true" />Show track
        </button>
        <select aria-label="Track period" value={hours} onChange={(event) => onHours(Number(event.target.value))} className="min-h-9 rounded-lg border border-border bg-card px-2 text-xs text-foreground">
          {TRACK_HOURS.map((value) => <option key={value} value={value}>{value < 48 ? `${value} hours` : `${value / 24} days`}</option>)}
        </select>
      </div>
      <div className="text-xs text-muted-foreground" role="status">
        {track.status === "loading" && "Loading track…"}
        {track.status === "ready" && `${track.points.length} positions in the ${track.hours} hours before ${utc(track.fetchedAt)}. Gaps mean the vessel was not heard.`}
        {track.status === "message" && track.message}
        {track.status === "ready" && (
          <button type="button" onClick={onHideTrack} className="ml-2 underline hover:text-primary">Hide track</button>
        )}
      </div>
      {/* A track can hold sources that the current positions do not. */}
      {track.status === "ready" && track.credits?.length > 0 && (
        <div className="text-xs text-muted-foreground">
          <p className="font-semibold text-foreground">Track source</p>
          <Credits lines={track.credits} />
        </div>
      )}
    </div>
  );
}

function VesselTable({ rows, total, loaded, filters, onFilters, selected, onSelect, nowMs }) {
  return (
    <div className="space-y-3">
      <Toolbar>
        <SearchInput value={filters.query} onChange={(query) => onFilters({ query })} placeholder="Search name, MMSI, IMO, call sign, destination…" />
        <FilterSelect label="Vessel type" value={filters.classId} onChange={(classId) => onFilters({ classId })} options={CLASS_OPTIONS} />
        <FilterSelect label="Activity" value={filters.activity} onChange={(activity) => onFilters({ activity })} options={ACTIVITY_OPTIONS} />
        <span className="text-xs tabular-nums text-muted-foreground">{rows.length} of {total}</span>
      </Toolbar>
      {rows.length === 0 ? (
        <EmptyState
          icon={Ship}
          title={!loaded ? "No positions loaded" : total ? "No vessel matches these filters" : "No vessels received"}
          message={!loaded ? "Positions appear here once the source answers." : total ? "Change the search or the filters to see more." : "The source has no recent AIS reports for this area."}
        />
      ) : (
        <div {...scrollRegion("Vessel table")} className="overflow-x-auto rounded-lg border border-border scrollbar-thin">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-secondary/40 text-left text-[10px] uppercase tracking-wide text-muted-foreground">
                {["Vessel", "Type", "Speed", "Course", "Last heard", "Destination"].map((label) => <th key={label} scope="col" className="px-3 py-2 font-semibold">{label}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((vessel) => (
                <tr key={vessel.mmsi} className={`border-b border-border/50 ${vessel.mmsi === selected ? "bg-primary/10" : ""}`}>
                  <td className="px-3 py-2">
                    <button type="button" aria-pressed={vessel.mmsi === selected} onClick={() => onSelect(vessel)} className="text-left font-semibold text-foreground hover:text-primary">
                      {vesselName(vessel)}
                    </button>
                    <div className="font-mono text-[10px] text-muted-foreground">{vessel.mmsi}</div>
                  </td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{vesselClass(vessel.ship_type).label}</td>
                  <td className="px-3 py-2 text-xs tabular-nums text-foreground">{formatSpeed(vessel.sog_kn)}</td>
                  <td className="px-3 py-2 text-xs tabular-nums text-foreground">{formatBearing(vessel.cog_deg)}</td>
                  <td className="px-3 py-2 text-xs tabular-nums text-foreground">{formatAge(ageMinutes(vessel, nowMs))}</td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{vessel.destination || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// OceanWatcher: last known vessel positions around Puerto Rico, as a view of
// the shared map. See docs/OCEAN_WATCHER.md.
export default function OceanWatcher() {
  const mapView = useMapView("ocean");
  const { store: mapStore } = mapView;
  const layersRef = useRef(/** @type {VesselLayers | null} */ (null));
  const [layersEpoch, setLayersEpoch] = useState(0);

  // `latest` is the last answer, good or not; `shown` the last one with
  // positions, kept on the map while the source is unreachable.
  const [feed, setFeed] = useState(/** @type {{latest: any, shown: any, loading: boolean}} */ ({ latest: null, shown: null, loading: true }));
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [filters, setFilters] = useState({ query: "", classId: "all", activity: "all" });
  const [selected, setSelected] = useState(/** @type {string | null} */ (null));
  const [hours, setHours] = useState(24);
  const [track, setTrack] = useState(/** @type {{status: string, points: any[], hours?: number, fetchedAt?: string, credits?: string[], message?: string}} */ ({ status: "idle", points: [] }));
  const trackRequest = useRef(/** @type {AbortController | null} */ (null));
  const loadRequest = useRef(/** @type {AbortController | null} */ (null));

  // ── positions ──────────────────────────────────────────────────────────────
  const load = useCallback(async () => {
    loadRequest.current?.abort();
    const controller = new AbortController();
    loadRequest.current = controller;
    setFeed((current) => ({ ...current, loading: true }));
    let latest;
    try {
      latest = await oceanClient.vessels({ signal: controller.signal });
    } catch (error) {
      if (controller.signal.aborted) return;
      latest = { status: "backend_unavailable", reason: `The Skywatcher backend did not answer (${error.message}).` };
    }
    if (controller.signal.aborted) return;
    setNowMs(Date.now());
    const good = latest?.status === "available" || latest?.status === "empty";
    setFeed((current) => ({ latest, shown: good ? latest : current.shown, loading: false }));
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(() => {
      // Ages keep counting even when no request is made.
      setNowMs(Date.now());
      if (!document.hidden) load();
    }, POLL_MS);
    return () => {
      clearInterval(timer);
      loadRequest.current?.abort();
      trackRequest.current?.abort();
    };
  }, [load]);

  const vessels = feed.shown?.vessels || NO_VESSELS;
  const visible = useMemo(
    () => filterVessels(vessels, { ...filters, nowMs }).sort((a, b) => Number(isMoving(b, nowMs)) - Number(isMoving(a, nowMs)) || (a.observed_at < b.observed_at ? 1 : -1)),
    [vessels, filters, nowMs],
  );
  const summary = useMemo(() => summarize(visible, nowMs), [visible, nowMs]);
  const vessel = vessels.find((row) => row.mmsi === selected) || null;

  const { latest, shown, loading } = feed;

  // ── selection and track ────────────────────────────────────────────────────
  const clearTrack = useCallback(() => {
    trackRequest.current?.abort();
    setTrack({ status: "idle", points: [] });
  }, []);
  const select = useCallback((mmsi) => {
    setSelected(mmsi);
    clearTrack();
  }, [clearTrack]);
  const center = (row) => mapStore.flyTo({ center: [row.lon, row.lat], minZoom: 10 });

  const fitArea = () => {
    const [west, south, east, north] = shown.bbox;
    mapStore.fitBounds([[west, south], [east, north]]);
  };

  const showTrack = async () => {
    trackRequest.current?.abort();
    const controller = new AbortController();
    trackRequest.current = controller;
    setTrack({ status: "loading", points: [] });
    try {
      const body = await oceanClient.track(selected, { hours, signal: controller.signal });
      if (controller.signal.aborted) return;
      setTrack(body.status === "available"
        ? { status: "ready", points: body.points, hours: body.hours, fetchedAt: body.fetched_at_utc, credits: body.source?.attribution }
        : { status: "message", points: [], message: body.reason });
    } catch (error) {
      if (!controller.signal.aborted) setTrack({ status: "message", points: [], message: `Track could not be loaded: ${error.message}` });
    }
  };

  // ── map layers ─────────────────────────────────────────────────────────────
  const selectRef = useRef(select);
  selectRef.current = select;
  useEffect(() => {
    if (!mapView.ready || !mapView.map) return undefined;
    const layers = new VesselLayers({ maplibregl, map: mapView.map, onSelect: (mmsi) => selectRef.current(mmsi) });
    layersRef.current = layers;
    setLayersEpoch((epoch) => epoch + 1);
    return () => {
      layers.destroy();
      layersRef.current = null;
    };
  }, [mapView.ready, mapView.map, mapView.epoch]);
  useEffect(() => { layersRef.current?.setVessels(vesselCollection(visible, { nowMs, selected })); }, [visible, nowMs, selected, layersEpoch]);
  useEffect(() => { layersRef.current?.setTrack(trackCollection(track.points)); }, [track.points, layersEpoch]);

  // ── notices ────────────────────────────────────────────────────────────────
  const failed = latest && latest !== shown;
  let notice = null;
  if (failed) {
    notice = (
      <div className="rounded-lg border border-amber-400/40 bg-slate-900/90 px-3 py-2 text-xs text-slate-200" role="alert">
        <span className="font-semibold">Vessel positions are not updating.</span> {latest.reason}{" "}
        {shown ? `Showing positions fetched ${utc(shown.fetched_at_utc)}.` : "No positions are loaded."}
      </div>
    );
  } else if (shown?.reason) {
    notice = <div className="rounded-lg border border-border bg-slate-900/90 px-3 py-2 text-xs text-slate-200" role="status">{shown.reason}</div>;
  }

  return (
    <MapViewFrame
      viewId="ocean"
      title="OceanWatcher"
      subtitle="Last known vessel positions around Puerto Rico. Not for navigation."
      icon={Anchor}
      notice={notice}
      actions={(
        <>
        <button type="button" onClick={fitArea} disabled={!shown?.bbox} aria-label="Fit the whole watched area" title="Fit the whole watched area" className="flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-secondary text-foreground hover:text-primary disabled:opacity-60">
          <Maximize className="h-4 w-4" aria-hidden="true" />
        </button>
        <button type="button" onClick={load} disabled={loading} aria-label="Refresh vessel positions" title="Refresh" className="flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-secondary text-foreground hover:text-primary disabled:opacity-60">
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin motion-reduce:animate-none" : ""}`} aria-hidden="true" />
        </button>
        </>
      )}
      panels={[
        {
          id: "feed", label: "Feed", icon: Info, placement: "side", defaultOpen: true,
          render: () => <FeedPanel feed={feed} summary={summary} nowMs={nowMs} />,
        },
        {
          id: "vessel", label: "Vessel", icon: Ship, placement: "side", defaultOpen: true,
          render: () => (
            <VesselPanel
              vessel={vessel} missing={Boolean(selected)} nowMs={nowMs} track={track} hours={hours} onHours={setHours}
              onShowTrack={showTrack} onHideTrack={clearTrack} onCenter={() => center(vessel)}
            />
          ),
        },
        {
          id: "vessels", label: "List", icon: Table2, placement: "bottom",
          render: () => (
            <VesselTable
              rows={visible} total={vessels.length} loaded={Boolean(shown)} filters={filters} selected={selected} nowMs={nowMs}
              onFilters={(patch) => setFilters((current) => ({ ...current, ...patch }))}
              onSelect={(row) => { select(row.mmsi); center(row); }}
            />
          ),
        },
      ]}
    />
  );
}
