import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useInRouterContext, useLocation } from "react-router-dom";
import { maplibregl } from "@/map/maplibre";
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
  CLICKABLE_LAYERS, EMPTY, IMPORTED_TRACK_LAYERS, MARKER_STYLES, gisSourceIdFor, importedTrackParam,
  installEvidenceLayers, lineBounds, removeEvidenceLayers, setLayersVisible, toLineCollection, toPointCollection,
} from "@/map/evidenceLayers";
import { OverlayPanel, OverlayToggle } from "@/components/overlay/overlayParts";
import { useFederationOverlayLayout as useOverlayLayout } from "@pr-federation/react";
import { useShell } from "@/components/overlay/ShellContext";
import { PinInfoPanel, bindPinHover, choosePanelSide, featuresAt, featuresToItems, mapSize, pinPanelSide, pinPanelWidth, usePinPanel } from "@/components/pin-info";

// Evidence tools of the shared map (ADR-0004).
//
// This used to be a self-contained map that each page embedded. The map now
// belongs to the application frame; this component keeps what was specific to
// the evidence views: it installs the evidence layers on the shared map while
// one of those views is showing, and renders the layer toggles, legend,
// spatial tools, GIS tools and track scrubber as overlay panels of that view.
// It is mounted once, so layer toggles and tool state survive moving between
// Observations, Routes, Airports and Spatial Truth.
//
// Pin information panel: hovering an observation, airport or infrastructure
// pin previews its whole record at once, on the side of the free map area with
// fewer pins; clicking a pin, a restricted zone, a flight corridor or an
// imported track opens the full panel. Polygons and lines get no hover preview:
// they cover the map and would open a preview under every pointer move.
//
// Imported tracks (Flight Archive → Track files) are fetched from the GIS layer
// only while their toggle is on. A link to `?imported_track=<track_id>` turns
// them on and fits the map to that track.
const IDLE_DENSITY_STATE = {
  status: "idle",
  message: "",
  data: EMPTY,
  matchedCount: 0,
  unmatchedCount: 0,
  totalObservations: 0,
  scopeState: "UNRESOLVED",
};
const IDLE_IMPORTED_STATE = { status: "idle", message: "", count: 0, simplified: 0 };

const TOOL_PANELS = [
  { id: "layers", label: "Layers", icon: Layers3 },
  { id: "tools", label: "Tools", icon: Ruler },
  { id: "track", label: "Track", icon: Timer },
  { id: "gis", label: "GIS", icon: ScanSearch },
];
const TOOL_IDS = TOOL_PANELS.map((panel) => panel.id);

// What each clickable layer shows in the pin panel. A map feature can hold less
// than the record it was drawn from (MapLibre drops null properties and turns
// nested values into JSON text), so the panel shows the record itself: the row
// the view handed over, or the polygon fetched from the backend, matched on
// the first of `keys` the feature carries.
const PIN_LAYERS = {
  "observations-dot": { label: "Observation", rows: "observations", keys: ["observation_id", "id"], titleKeys: ["callsign", "tail_number", "observation_id"], options: { subtitleKey: "observed_at" } },
  "airports-dot": { label: "Airport", rows: "airports", keys: ["airport_id", "id"], titleKeys: ["airport_name", "icao_code", "faa_code", "airport_id"], options: { subtitleKey: "municipality" } },
  "assets-dot": { label: "Infrastructure", rows: "assets", keys: ["asset_id", "id"], titleKeys: ["asset_name", "name", "asset_id"], options: { subtitleKey: "asset_type" } },
  "zones-fill": { label: "Restricted zone", geo: "zones", keys: ["feature_id"], titleKeys: ["name", "feature_id"], options: { subtitleKey: "type" } },
  "corridors-fill": { label: "Flight corridor", geo: "corridors", keys: ["corridor_id"], titleKeys: ["name", "corridor_id"], options: { subtitleKey: "purpose" } },
  "imported-tracks-line": { label: "Imported track", geo: "importedTracks", keys: ["track_id"], titleKeys: ["callsign_raw", "registration_raw", "label_raw", "source_filename"], options: { subtitleKey: "first_time_utc" } },
  "imported-tracks-untimed": { label: "Imported path (not fully timed)", geo: "importedTracks", keys: ["track_id"], titleKeys: ["callsign_raw", "registration_raw", "label_raw", "source_filename"], options: { subtitleKey: "source_filename" } },
};
// Hover previews and the side choice use the point layers (there are no
// cluster layers); a click also opens zones, corridors and imported tracks.
const POINT_LAYERS = ["observations-dot", "airports-dot", "assets-dot"];
const AREA_LAYERS = CLICKABLE_LAYERS.filter((layer) => !POINT_LAYERS.includes(layer));
const PIN_LAYER_LABELS = Object.fromEntries(Object.entries(PIN_LAYERS).map(([id, spec]) => [id, spec.label]));
const NO_RECORD_OPTIONS = {};
const pinRecordOptions = (item) => PIN_LAYERS[item?.layerId]?.options ?? NO_RECORD_OPTIONS;

function sameItems(a, b) {
  return a.length === b.length && a.every((item, i) => item.id === b[i].id);
}

// Rows indexed by one key, rebuilt only when the view hands over new rows.
const rowIndexes = new WeakMap();
function findRecord(records, key, value) {
  if (!Array.isArray(records) || value == null) return null;
  let byKey = rowIndexes.get(records);
  if (!byKey) {
    byKey = new Map();
    rowIndexes.set(records, byKey);
  }
  let index = byKey.get(key);
  if (!index) {
    index = new Map();
    for (const record of records) {
      const id = record?.[key];
      if (id != null && !index.has(String(id))) index.set(String(id), record);
    }
    byKey.set(key, index);
  }
  return index.get(String(value)) ?? null;
}

function firstText(record, keys) {
  for (const key of keys) {
    const value = record?.[key];
    if (value != null && String(value).trim() !== "") return String(value);
  }
  return undefined;
}

// Properties of the fetched polygons, kept per collection so the index above
// is built once per fetch.
const geoRecords = new WeakMap();
function polygonRecords(collection) {
  if (!collection) return null;
  let records = geoRecords.get(collection);
  if (!records) {
    records = (collection.features ?? []).map((feature) => feature?.properties);
    geoRecords.set(collection, records);
  }
  return records;
}

// Panel items for map features, each carrying the whole record it was drawn from.
function pinItemsFor(features, { evidence, geo }) {
  const pins = (features ?? []).filter((feature) => !feature?.properties?.cluster);
  return featuresToItems(pins, { layerLabels: PIN_LAYER_LABELS }).map((item, i) => {
    const layerId = pins[i]?.layer?.id;
    const spec = PIN_LAYERS[layerId];
    if (!spec) return item;
    const records = spec.rows ? evidence?.[spec.rows] : polygonRecords(geo?.[spec.geo]);
    const key = spec.keys.find((candidate) => item.properties?.[candidate] != null);
    const record = key ? findRecord(records, key, item.properties[key]) : null;
    const properties = record ?? item.properties;
    return { ...item, layerId, title: firstText(properties, spec.titleKeys), properties };
  });
}

async function fetchGeojson(path) {
  try {
    const res = await fetch(`${appParams.apiBaseUrl}${path}`);
    if (!res.ok) return EMPTY;
    return await res.json();
  } catch {
    return EMPTY;
  }
}

async function fetchImportedTracks() {
  const res = await fetch(`${appParams.apiBaseUrl}/gis/layers/imported_tracks.geojson`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const body = await res.json();
  return { type: "FeatureCollection", features: Array.isArray(body?.features) ? body.features : [] };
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
  const { map, view, ready, styleKey, evidence, slots, insets, overlay } = useSharedMap();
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
  const insetsRef = useRef(insets);
  insetsRef.current = insets;
  const pinPanel = usePinPanel();
  const pinPanelRef = useRef(pinPanel);
  pinPanelRef.current = pinPanel;
  const closePinPanel = pinPanel.close;

  const [showZones, setShowZones] = useState(true);
  const [showCorridors, setShowCorridors] = useState(true);
  const [showHeatmap, setShowHeatmap] = useState(false);
  const [showTerrain, setShowTerrain] = useState(false);
  const [showMunicipios, setShowMunicipios] = useState(false);
  const [mapReady, setMapReady] = useState(false);
  const [densityState, setDensityState] = useState(IDLE_DENSITY_STATE);
  const [densityRequest, setDensityRequest] = useState(0);
  const [showImported, setShowImported] = useState(false);
  const [importedState, setImportedState] = useState(IDLE_IMPORTED_STATE);
  const [importedRequest, setImportedRequest] = useState(0);
  const [routeFocus, setRouteFocus] = useState(null);
  const [focusTrack, setFocusTrack] = useState(null);
  const [focusNote, setFocusNote] = useState("");
  const inRouter = useInRouterContext();
  const showRef = useRef({ zones: showZones, corridors: showCorridors, heatmap: showHeatmap, municipios: showMunicipios, importedTracks: showImported });
  showRef.current = { zones: showZones, corridors: showCorridors, heatmap: showHeatmap, municipios: showMunicipios, importedTracks: showImported };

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
      map.on("mouseenter", layer, enter);
      map.on("mouseleave", layer, leave);
      handlers.push(["mouseenter", layer, enter], ["mouseleave", layer, leave]);
    }

    // Pin panel. No preview and no panel while a spatial or GIS tool is
    // drawing on the map: its clicks are the tool's.
    const pinItems = (features) => pinItemsFor(features, { evidence: evidenceRef.current, geo: geoRef.current });
    const sideFor = (point, mode = "preview") => pinPanelSide(map, POINT_LAYERS, { insets: insetsRef.current, pointerX: point.x, mode });
    // A click keeps the preview's side so the panel does not jump, unless the
    // wider full panel would cover the clicked pin there. One point on the far
    // side makes `keep` the quieter side, so only that clearance rule moves it.
    const fullSideFrom = (point, keep) => {
      const insets = insetsRef.current;
      const { width, height } = mapSize(map);
      const far = keep === "left" ? width - (insets.right || 0) - 1 : (insets.left || 0) + 1;
      const panelWidth = pinPanelWidth({ width, insets, mode: "full" });
      return choosePanelSide({ points: [{ x: far }], width, height, insets, pointerX: point.x, panelWidth });
    };
    const unbindHover = bindPinHover(map, {
      layers: POINT_LAYERS,
      isLocked: () => spatialToolActiveRef.current,
      onHover: ({ features, point }) => {
        const items = pinItems(features);
        if (items.length) pinPanelRef.current.preview({ items, side: sideFor(point) });
      },
      onLeave: () => pinPanelRef.current.release(),
      onMove: (event) => pinPanelRef.current.track(event.point.x),
    });
    // One handler for the whole map, so a pin on top of a zone opens once.
    // Pins win over the polygons under them.
    const click = (e) => {
      if (spatialToolActiveRef.current) return;
      const pins = pinItems(featuresAt(map, e.point, POINT_LAYERS));
      const items = pins.length ? pins : pinItems(featuresAt(map, e.point, AREA_LAYERS));
      if (!items.length) return;
      // Where pins overlap, open the one the preview was stepped to, where it was.
      const panel = pinPanelRef.current;
      const same = Boolean(panel.mode) && sameItems(panel.items, items);
      panel.open({ items, index: same ? panel.index : 0, side: same ? fullSideFrom(e.point, panel.side) : sideFor(e.point, "full") });
    };
    map.on("click", click);
    setMapReady(true);

    // The buffered polygons and the heatmap come from the backend; the flat
    // row shape the pages hold does not carry that geometry.
    if (!geoRef.current.zones) {
      Promise.all([
        fetchGeojson("/geo/infrastructure.geojson"),
        fetchGeojson("/geo/corridors.geojson"),
        fetchGeojson("/geo/observations/heatmap.geojson"),
      ]).then(([zones, corridors, heatmap]) => {
        geoRef.current = { ...geoRef.current, zones, corridors, heatmap };
        if (disposed) return;
        map.getSource("zones")?.setData(zones);
        map.getSource("corridors")?.setData(corridors);
        map.getSource("obs-heatmap")?.setData(heatmap);
      });
    }

    return () => {
      disposed = true;
      setMapReady(false);
      pinPanelRef.current.close();
      unbindHover();
      for (const [eventName, layer, handler] of handlers) map.off(eventName, layer, handler);
      map.off("click", click);
      try { map.removeControl(navigation); } catch { /* already detached */ }
      try { map.removeControl(attribution); } catch { /* already detached */ }
      try { map.getCanvas().style.cursor = ""; } catch { /* map gone */ }
      removeEvidenceLayers(map);
    };
  }, [attached, map]);

  // The panel belongs to the view it was opened on: moving to another view, or
  // to a page that hides the map, closes it.
  useEffect(() => {
    closePinPanel();
  }, [view, closePinPanel]);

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

  // Imported tracks: fetched (again) each time they are turned on, retried or
  // asked for by a link, so a file imported a moment ago is on the map.
  const loadImported = useCallback(() => {
    setImportedState({ ...IDLE_IMPORTED_STATE, status: "loading" });
    setShowImported(true);
    setImportedRequest((request) => request + 1);
  }, []);

  const toggleImported = () => {
    if (showImported) {
      setShowImported(false);
      setImportedState(IDLE_IMPORTED_STATE);
      setFocusNote("");
      return;
    }
    loadImported();
  };

  useEffect(() => {
    if (!mapReady) return undefined;
    setLayersVisible(map, IMPORTED_TRACK_LAYERS, showImported);
    if (!showImported) {
      map.getSource("imported-tracks")?.setData(EMPTY);
      geoRef.current = { ...geoRef.current, importedTracks: EMPTY };
      return undefined;
    }
    let cancelled = false;
    fetchImportedTracks()
      .then((collection) => {
        if (cancelled) return;
        geoRef.current = { ...geoRef.current, importedTracks: collection };
        map.getSource("imported-tracks")?.setData(collection);
        setImportedState({ status: "ready", message: "", count: collection.features.length, simplified: collection.features.filter((feature) => feature.properties?.simplified === true).length });
      })
      .catch((error) => {
        if (!cancelled) setImportedState({
          status: "error",
          message: error instanceof Error ? error.message : String(error),
          count: 0, simplified: 0,
        });
      });
    return () => {
      cancelled = true;
    };
  }, [showImported, mapReady, importedRequest, map]);

  // "Open on map" from Flight Archive → Track files.
  useEffect(() => {
    const trackId = importedTrackParam(routeFocus?.search);
    if (trackId == null) return;
    setFocusNote("");
    setFocusTrack(trackId);
    loadImported();
  }, [routeFocus, loadImported]);

  useEffect(() => {
    if (focusTrack == null || !mapReady || importedState.status === "loading") return;
    if (importedState.status === "ready") {
      const feature = (geoRef.current.importedTracks?.features ?? [])
        .find((candidate) => Number(candidate?.properties?.track_id) === focusTrack);
      const bounds = lineBounds(feature);
      if (bounds) map.fitBounds(bounds, { padding: 60, maxZoom: 13 });
      else setFocusNote(`Imported track #${focusTrack} is not on the map layer.`);
    }
    setFocusTrack(null);
  }, [focusTrack, importedState.status, mapReady, map]);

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
    () => [
      "observations", "airports", ...(showZones ? ["restricted_zones"] : []), ...(showCorridors ? ["corridors"] : []),
      ...(showMunicipios ? ["municipios"] : []), ...(showImported ? ["imported_tracks"] : []),
    ],
    [showZones, showCorridors, showMunicipios, showImported],
  );
  const applyGisLayerVisibility = useCallback((visible) => {
    if (visible.restricted_zones !== undefined) setShowZones(true);
    if (visible.corridors !== undefined) setShowCorridors(true);
    if (visible.municipios !== undefined) setShowMunicipios(true);
    if (visible.imported_tracks !== undefined) loadImported();
  }, [loadImported]);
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
          <ToggleChip label="Imported tracks" active={showImported} onClick={toggleImported} />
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

        {showImported && importedState.status === "loading" && (
          <div className="mt-2 text-[10px] text-muted-foreground" role="status">
            Loading imported tracks…
          </div>
        )}
        {showImported && importedState.status === "error" && (
          <div className="mt-2 flex flex-col gap-1 rounded-md border border-destructive/40 bg-destructive/10 px-2 py-1.5 text-[10px] text-destructive" role="alert">
            <span>Imported tracks unavailable. {importedState.message}</span>
            <button type="button" className="self-start font-semibold underline" onClick={loadImported}>Retry imported tracks</button>
          </div>
        )}
        {showImported && importedState.status === "ready" && (
          <div className="mt-2 text-[10px] text-muted-foreground" role="status">
            {importedState.count
              ? `${importedState.count} imported track(s) drawn. Solid: every point timed; dashed: untimed or partly timed.${importedState.simplified ? ` ${importedState.simplified} drawn simplified (points evenly thinned for the map); Flight Archive → Track files → Download GeoJSON has every point.` : ""}`
              : "No imported tracks yet. Import CSV, KML, KMZ or GPX files in Flight Archive → Track files."}
            {focusNote && <span className="block">{focusNote}</span>}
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
          {showImported && (
            <>
              <span className="flex items-center gap-1.5"><span className="inline-block h-0 w-3 border-t-2" style={{ borderColor: MARKER_STYLES.importedTrack }} /> Imported track (timed)</span>
              <span className="flex items-center gap-1.5"><span className="inline-block h-0 w-3 border-t-2 border-dashed" style={{ borderColor: MARKER_STYLES.importedTrack }} /> Imported path (untimed or partly timed)</span>
            </>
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

  // Rendered into the map host's overlay layer: it covers the whole map box,
  // so the insets place the panel in the area the view's chrome leaves free.
  const pinPanelNode = overlay && createPortal(
    <PinInfoPanel
      mode={pinPanel.mode}
      items={pinPanel.items}
      index={pinPanel.index}
      side={pinPanel.side}
      insets={insets}
      label="Map record"
      recordOptions={pinRecordOptions}
      onIndexChange={pinPanel.setIndex}
      onClose={pinPanel.close}
      onExpand={pinPanel.expand}
      onPointerEnter={pinPanel.hold}
      onPointerLeave={pinPanel.release}
    />,
    overlay,
  );

  return (
    <>
      {inRouter && <RouteFocus onSearch={setRouteFocus} />}
      {toggles}
      {panelNodes}
      {pinPanelNode}
    </>
  );
}

// Hands the evidence tools each route's query string (a fresh object every
// time, so returning to the same link focuses its track again). Rendered only
// inside a router.
function RouteFocus({ onSearch }) {
  const { search } = useLocation();
  useEffect(() => {
    onSearch({ search });
  }, [search, onSearch]);
  return null;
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
