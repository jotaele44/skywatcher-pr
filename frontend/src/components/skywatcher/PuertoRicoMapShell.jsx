import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import * as maplibregl from "maplibre-gl";
import { Layers3, MapPin, Ruler, ScanSearch, Timer } from "lucide-react";
import { appParams } from "@/lib/app-params";
import { parseObservationDensityGeojson } from "@/lib/observation-density";
import { useSpatialTools, SpatialToolsPanel } from "./SpatialToolsPanel";
import TrackTimeScrubber from "./TrackTimeScrubber";
import { GisViewerControls, useGisViewer } from "./GisViewerControls";
import { GisAnalysisPanel, useGisAnalysis } from "./GisAnalysisPanel";
import { createGisClient } from "@/lib/gis/gisApi";
import { createAirspaceClient } from "@/lib/gis/airspaceApi";
import { useSharedMap } from "@/map/SharedMap";
import { isEvidenceView, OSM_STYLE_ID, PR_CENTER, PR_ZOOM } from "@/map/views";
import {
  CLICKABLE_LAYERS, EMPTY, MARKER_STYLES, gisSourceIdFor, installEvidenceLayers, removeEvidenceLayers,
  setLayersVisible, toLineCollection, toPointCollection,
} from "@/map/evidenceLayers";
import { OverlayPanel, OverlayToggle } from "@/components/overlay/overlayParts";
import { useFederationOverlayLayout as useOverlayLayout } from "@pr-federation/react";
import { useShell } from "@/components/overlay/ShellContext";

// Evidence tools of the shared map (ADR-0004).
//
// This used to be a self-contained map that each page embedded. The map now
// belongs to the application frame; this component keeps what was specific to
// the evidence views: it installs the evidence layers on the shared map while
// one of those views is showing, and renders the layer toggles, legend,
// spatial tools, GIS tools and track scrubber as overlay panels of that view.
// It is mounted once, so layer toggles and tool state survive moving between
// Observations, Routes, Airports and Spatial Truth.
const IDLE_DENSITY_STATE = {
  status: "idle",
  message: "",
  data: EMPTY,
  matchedCount: 0,
  unmatchedCount: 0,
  totalObservations: 0,
  scopeState: "UNRESOLVED",
};

const TOOL_PANELS = [
  { id: "layers", label: "Layers", icon: Layers3 },
  { id: "tools", label: "Tools", icon: Ruler },
  { id: "track", label: "Track", icon: Timer },
  { id: "gis", label: "GIS", icon: ScanSearch },
];
const TOOL_IDS = TOOL_PANELS.map((panel) => panel.id);

async function fetchGeojson(path) {
  try {
    const res = await fetch(`${appParams.apiBaseUrl}${path}`);
    if (!res.ok) return EMPTY;
    return await res.json();
  } catch {
    return EMPTY;
  }
}

async function fetchObservationDensity() {
  const res = await fetch(`${appParams.apiBaseUrl}/geo/municipios/observation_density.geojson`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return parseObservationDensityGeojson(await res.json());
}

// Mounted by the application frame. Renders nothing until the first evidence
// view is opened, so other routes pay for none of it.
export default function PuertoRicoMapShell() {
  const { view } = useSharedMap();
  const [used, setUsed] = useState(false);
  useEffect(() => {
    if (isEvidenceView(view)) setUsed(true);
  }, [view]);
  return used ? <EvidenceTools /> : null;
}

function EvidenceTools() {
  const { map, view, ready, styleKey, evidence, slots } = useSharedMap();
  const { compact } = useShell();
  const onEvidenceView = isEvidenceView(view);
  // Stay attached while a data-first page hides the map; let go as soon as the
  // map is given to another kind of view or another basemap.
  const attached = Boolean(map) && ready && styleKey === OSM_STYLE_ID && (view === null || onEvidenceView);

  const mapRef = useRef(null);
  mapRef.current = attached ? map : null;
  const spatialToolActiveRef = useRef(false);
  const geoRef = useRef({});
  const evidenceRef = useRef(evidence);
  evidenceRef.current = evidence;

  const [hover, setHover] = useState(null);
  const [showZones, setShowZones] = useState(true);
  const [showCorridors, setShowCorridors] = useState(true);
  const [showHeatmap, setShowHeatmap] = useState(false);
  const [showTerrain, setShowTerrain] = useState(false);
  const [showMunicipios, setShowMunicipios] = useState(false);
  const [mapReady, setMapReady] = useState(false);
  const [densityState, setDensityState] = useState(IDLE_DENSITY_STATE);
  const [densityRequest, setDensityRequest] = useState(0);
  const showRef = useRef({ zones: showZones, corridors: showCorridors, heatmap: showHeatmap, municipios: showMunicipios });
  showRef.current = { zones: showZones, corridors: showCorridors, heatmap: showHeatmap, municipios: showMunicipios };

  const panels = useOverlayLayout("skywatcher.overlay.evidence-tools", TOOL_IDS, { exclusive: compact });

  // ── layers on the shared map ───────────────────────────────────────────────
  useEffect(() => {
    if (!attached) return undefined;
    let disposed = false;
    const navigation = new maplibregl.NavigationControl({ showCompass: false });
    const attribution = new maplibregl.AttributionControl({ compact: true });
    map.addControl(navigation, "top-right");
    map.addControl(attribution, "bottom-right");

    installEvidenceLayers(map, { rows: evidenceRef.current, geo: geoRef.current, show: showRef.current });

    const handlers = [];
    for (const layer of CLICKABLE_LAYERS) {
      const enter = () => { map.getCanvas().style.cursor = "pointer"; };
      const leave = () => { map.getCanvas().style.cursor = ""; };
      const click = (e) => {
        if (spatialToolActiveRef.current) return;
        const f = e.features[0];
        setHover({ point: e.point, props: f.properties });
      };
      map.on("mouseenter", layer, enter);
      map.on("mouseleave", layer, leave);
      map.on("click", layer, click);
      handlers.push(["mouseenter", layer, enter], ["mouseleave", layer, leave], ["click", layer, click]);
    }
    const dismiss = () => setHover(null);
    map.on("movestart", dismiss);
    setMapReady(true);

    // The buffered polygons and the heatmap come from the backend; the flat
    // row shape the pages hold does not carry that geometry.
    if (!geoRef.current.zones) {
      Promise.all([
        fetchGeojson("/geo/infrastructure.geojson"),
        fetchGeojson("/geo/corridors.geojson"),
        fetchGeojson("/geo/observations/heatmap.geojson"),
      ]).then(([zones, corridors, heatmap]) => {
        geoRef.current = { zones, corridors, heatmap };
        if (disposed) return;
        map.getSource("zones")?.setData(zones);
        map.getSource("corridors")?.setData(corridors);
        map.getSource("obs-heatmap")?.setData(heatmap);
      });
    }

    return () => {
      disposed = true;
      setMapReady(false);
      setHover(null);
      for (const [eventName, layer, handler] of handlers) map.off(eventName, layer, handler);
      map.off("movestart", dismiss);
      try { map.removeControl(navigation); } catch { /* already detached */ }
      try { map.removeControl(attribution); } catch { /* already detached */ }
      try { map.getCanvas().style.cursor = ""; } catch { /* map gone */ }
      removeEvidenceLayers(map);
    };
  }, [attached, map]);

  // Rows the current view hands over (already filtered by that view).
  useEffect(() => {
    if (!mapReady) return;
    map.getSource("observations")?.setData(toPointCollection(evidence.observations));
    map.getSource("airports")?.setData(toPointCollection(evidence.airports));
    map.getSource("assets")?.setData(toPointCollection(evidence.assets));
    map.getSource("routes")?.setData(toLineCollection(evidence.routes));
  }, [evidence, mapReady, map]);

  useEffect(() => {
    if (mapReady) setLayersVisible(map, ["zones-fill", "zones-line"], showZones);
  }, [showZones, mapReady, map]);
  useEffect(() => {
    if (mapReady) setLayersVisible(map, ["corridors-fill", "corridors-line"], showCorridors);
  }, [showCorridors, mapReady, map]);
  useEffect(() => {
    if (mapReady) setLayersVisible(map, ["obs-heatmap-layer"], showHeatmap);
  }, [showHeatmap, mapReady, map]);

  useEffect(() => {
    if (!mapReady) return;
    setLayersVisible(map, ["hillshade"], showTerrain);
    if (showTerrain) {
      map.setTerrain({ source: "terrain-dem", exaggeration: 1.3 });
      map.easeTo({ pitch: 55, duration: 600 });
    } else {
      map.setTerrain(null);
      if (map.getPitch() !== 0) map.easeTo({ pitch: 0, duration: 600 });
    }
  }, [showTerrain, mapReady, map]);

  useEffect(() => {
    if (!mapReady) return undefined;
    setLayersVisible(map, ["municipios-fill", "municipios-line"], showMunicipios);
    const source = map.getSource("municipios");
    if (!showMunicipios) {
      source?.setData(EMPTY);
      return undefined;
    }
    source?.setData(EMPTY);
    let cancelled = false;
    fetchObservationDensity()
      .then((density) => {
        if (cancelled) return;
        map.getSource("municipios")?.setData(density.data);
        setDensityState({ ...IDLE_DENSITY_STATE, status: "ready", ...density });
      })
      .catch((error) => {
        if (!cancelled) setDensityState({
          ...IDLE_DENSITY_STATE,
          status: "error",
          message: error instanceof Error ? error.message : String(error),
        });
      });
    return () => {
      cancelled = true;
    };
  }, [showMunicipios, mapReady, densityRequest, map]);

  const toggleMunicipios = () => {
    if (showMunicipios) {
      setShowMunicipios(false);
      setDensityState(IDLE_DENSITY_STATE);
      return;
    }
    setDensityState({ ...IDLE_DENSITY_STATE, status: "loading" });
    setShowMunicipios(true);
  };

  const retryDensity = () => {
    setDensityState({ ...IDLE_DENSITY_STATE, status: "loading" });
    setDensityRequest((request) => request + 1);
  };

  const { observations, airports, assets } = evidence;
  const spatialToolTargets = useMemo(
    () => ({
      Observations: () => toPointCollection(observations).features,
      Airports: () => toPointCollection(airports).features,
      Assets: () => toPointCollection(assets).features,
    }),
    [observations, airports, assets],
  );
  const spatialTools = useSpatialTools({ mapRef, mapReady, targets: spatialToolTargets, interactionLockRef: spatialToolActiveRef });

  const gisClient = useMemo(() => createGisClient(appParams.apiBaseUrl), []);
  const airspaceClient = useMemo(() => createAirspaceClient(appParams.apiBaseUrl), []);
  const gisActiveLayers = useMemo(
    () => ["observations", "airports", ...(showZones ? ["restricted_zones"] : []), ...(showCorridors ? ["corridors"] : []), ...(showMunicipios ? ["municipios"] : [])],
    [showZones, showCorridors, showMunicipios],
  );
  const applyGisLayerVisibility = useCallback((visible) => {
    if (visible.restricted_zones !== undefined) setShowZones(true);
    if (visible.corridors !== undefined) setShowCorridors(true);
    if (visible.municipios !== undefined) setShowMunicipios(true);
  }, []);
  const homeView = useMemo(() => ({ center: PR_CENTER, zoom: PR_ZOOM }), []);
  const gisViewer = useGisViewer({
    mapRef,
    mapReady,
    client: gisClient,
    producerRepo: "skywatcher-pr",
    homeView,
    activeLayers: gisActiveLayers,
    sourceIdFor: gisSourceIdFor,
    applyLayerVisibility: applyGisLayerVisibility,
  });
  const gisAnalysis = useGisAnalysis({
    mapRef,
    mapReady,
    client: gisClient,
    airspace: airspaceClient,
    catalog: gisViewer.catalog,
    interactionLockRef: spatialToolActiveRef,
    onActivate: () => spatialTools.setMode("off"),
  });

  if (!onEvidenceView) return null;

  const toggles = slots.toggles && createPortal(
    <>
      {TOOL_PANELS.map((panel) => (
        <OverlayToggle key={panel.id} id={`tool-${panel.id}`} label={panel.label} icon={panel.icon} open={panels.isOpen(panel.id)} onToggle={() => panels.toggle(panel.id)} />
      ))}
      {evidence.diagnostic && (
        <span className="ml-1 shrink-0 rounded-full border border-[hsl(262_52%_60%/0.35)] bg-[hsl(262_52%_60%/0.14)] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[hsl(262_60%_76%)]">
          Diagnostic / Sample
        </span>
      )}
    </>,
    slots.toggles,
  );

  const panelNodes = slots.panels && createPortal(
    <>
      <OverlayPanel id="tool-layers" title="Layers" open={panels.isOpen("layers")} onClose={() => panels.close("layers")}>
        <div className="flex flex-wrap items-center gap-1.5">
          <ToggleChip label="Zones" active={showZones} onClick={() => setShowZones((v) => !v)} />
          <ToggleChip label="Corridors" active={showCorridors} onClick={() => setShowCorridors((v) => !v)} />
          <ToggleChip label="Heatmap" active={showHeatmap} onClick={() => setShowHeatmap((v) => !v)} />
          <ToggleChip label="Terrain" active={showTerrain} onClick={() => setShowTerrain((v) => !v)} />
          <ToggleChip label="Municipios" active={showMunicipios} onClick={toggleMunicipios} />
        </div>

        {showMunicipios && densityState.status === "loading" && (
          <div className="mt-2 text-[10px] text-muted-foreground" role="status">
            Loading municipio observation density…
          </div>
        )}
        {showMunicipios && densityState.status === "error" && (
          <div className="mt-2 flex flex-col gap-1 rounded-md border border-destructive/40 bg-destructive/10 px-2 py-1.5 text-[10px] text-destructive" role="alert">
            <span>Municipio density unavailable; no zero-observation inference was made. {densityState.message}</span>
            <button type="button" className="self-start font-semibold underline" onClick={retryDensity}>Retry municipio density</button>
          </div>
        )}
        {showMunicipios && densityState.status === "ready" && (
          <div className="mt-2 text-[10px] text-muted-foreground" role="status">
            {densityState.matchedCount} matched · {densityState.unmatchedCount} unresolved · {densityState.totalObservations} total · identity effect NONE · {densityState.scopeState}
          </div>
        )}

        <div className="mt-3 flex flex-col gap-1.5 border-t border-border pt-2 text-[10px] text-muted-foreground">
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: MARKER_STYLES.observation }} /> Observation</span>
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: MARKER_STYLES.airport }} /> Airport</span>
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: MARKER_STYLES.asset }} /> Infrastructure</span>
          <span className="flex items-center gap-1.5"><span className="inline-block h-0 w-3 border-t-2 border-dashed" style={{ borderColor: "hsl(190 100% 60%)" }} /> Route segment</span>
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm border" style={{ borderColor: "hsl(0 84% 60% / 0.6)", background: "hsl(0 84% 60% / 0.15)" }} /> Restricted zone</span>
          <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm border" style={{ borderColor: "hsl(38 100% 56% / 0.6)", background: "hsl(38 100% 56% / 0.15)" }} /> Flight corridor</span>
          {showMunicipios && (
            <span className="flex items-center gap-1.5">
              <span
                className="h-2 w-10 rounded-sm border border-border"
                style={{ background: "linear-gradient(to right, rgba(94,234,212,0.05), rgba(94,234,212,0.75))" }}
              />
              Obs. density (low→high)
            </span>
          )}
          <span className="flex items-center gap-1 font-mono"><MapPin className="h-3 w-3" /> MapLibre / OSM</span>
        </div>
      </OverlayPanel>

      <OverlayPanel id="tool-tools" title="Spatial tools" open={panels.isOpen("tools")} onClose={() => panels.close("tools")} bodyClassName="map-frame-flush" keepMounted={false}>
        <SpatialToolsPanel {...spatialTools} />
      </OverlayPanel>

      <OverlayPanel id="tool-track" title="Track scrubber" open={panels.isOpen("track")} onClose={() => panels.close("track")} bodyClassName="map-frame-flush" keepMounted={false}>
        <TrackTimeScrubber map={mapRef.current} mapReady={mapReady} />
      </OverlayPanel>

      <OverlayPanel id="tool-gis" title="GIS" open={panels.isOpen("gis")} onClose={() => panels.close("gis")} bodyClassName="map-frame-flush" keepMounted={false}>
        <GisViewerControls {...gisViewer} />
        <GisAnalysisPanel {...gisAnalysis} />
      </OverlayPanel>
    </>,
    slots.panels,
  );

  return (
    <>
      {toggles}
      {panelNodes}
      {hover && (
        <div
          className="map-hover-tip rounded-md border border-border bg-popover px-2.5 py-1.5 text-[10px] shadow-lg"
          style={{ left: hover.point.x, top: hover.point.y }}
        >
          <p className="font-semibold text-foreground">
            {hover.props.callsign || hover.props.airport_name || hover.props.asset_name || hover.props.name || "Record"}
          </p>
          {hover.props.latitude != null && (
            <p className="font-mono text-muted-foreground">
              {Number(hover.props.latitude).toFixed(3)}, {Number(hover.props.longitude).toFixed(3)}
            </p>
          )}
          {hover.props.type && <p className="text-muted-foreground">{hover.props.type}</p>}
        </div>
      )}
    </>
  );
}

function ToggleChip({ label, active, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide transition-colors ${
        active
          ? "border-primary/50 bg-primary/15 text-primary"
          : "border-border text-muted-foreground hover:text-foreground"
      }`}
    >
      {label}
    </button>
  );
}
