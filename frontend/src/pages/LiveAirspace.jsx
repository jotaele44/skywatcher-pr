import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { maplibregl } from "@/map/maplibre";
import { liveClient } from "@/api/liveClient";
import { LiveMapEngine, STYLE_ERROR, liveBasemap } from "@/live/liveMapEngine";
import { useMapView } from "@/map/SharedMap";
import { insetOffset } from "@/map/sharedMapStore";
import { useShell } from "@/components/overlay/ShellContext";
import { findBaseLayer, findOverlay } from "@/live/sourceCatalog";
import {
  UNIT_SYSTEMS, aircraftFeatureCollection, appendTrailPoint, distanceNm, formatAltitude,
  mergeSnapshot, normalizeAircraft, trailSegments,
} from "@/live/aircraftModel";
import { MAX_AREA_POINTS, NO_FILTERS, activeFilterCount, applyFilters, normalizeFilters } from "@/live/filters";
import { rangeRingCollection, requestBox, tiltedBounds } from "@/live/geo";
import {
  DEFAULT_SETTINGS, browserTimeZone, loadSettings, normalizeSettings, saveSettings, togglePanel,
} from "@/live/liveSettings";
import { decodeView, encodeView } from "@/live/shareView";
import { createSignal } from "@/live/signal";
import { frameToAircraft } from "@/live/timelineModel";
import { useReplay } from "@/live/useReplay";
import { normalizeViewport } from "@/console/viewportState";
import { BasemapSwitch, SideButtons, TopButtons } from "@/components/live/MapButtons";
import AircraftCard from "@/components/live/AircraftCard";
import AircraftSidebar from "@/components/live/AircraftSidebar";
import CursorReadout from "@/components/live/CursorReadout";
import FiltersPanel, { AreaDrawing } from "@/components/live/FiltersPanel";
import LayerMenu from "@/components/live/LayerMenu";
import PanelsMenu from "@/components/live/PanelsMenu";
import SettingsPanel from "@/components/live/SettingsPanel";
import SourcesPanel from "@/components/live/SourcesPanel";
import StatusStrip from "@/components/live/StatusStrip";
import Timeline from "@/components/live/Timeline";

const VIEWPORT_KEY = "skywatcher.live.viewport.v1";
const ADDRESS_EVERY_MS = 1500;
const LAYER_3D_ERROR = "sw-aircraft-3d";
const TERRAIN_ERROR = "sw-terrain";
const EMPTY_FC = { type: "FeatureCollection", features: [] };
const STATIC_FIELDS = ["t", "r", "category", "dbFlags", "desc", "ownOp"];

function loadLiveViewport(home) {
  try {
    const raw = globalThis.localStorage?.getItem(VIEWPORT_KEY);
    if (raw) return normalizeViewport(JSON.parse(raw));
  } catch {
    // fall through to home
  }
  return normalizeViewport({ center: home.center, zoom: home.zoom });
}

// Saved settings, overridden for this visit by what the page address asks for.
function openingView() {
  const link = decodeView(globalThis.location?.search || "");
  const saved = loadSettings();
  const settings = normalizeSettings({
    ...saved,
    ...(link.baseLayer && findBaseLayer(link.baseLayer) ? { baseLayer: link.baseLayer } : {}),
    ...(link.overlays ? { overlays: link.overlays } : {}),
    ...(link.filters ? { filters: link.filters } : {}),
    ...(link.mode3d === undefined ? {} : { mode3d: link.mode3d }),
    ...(link.replayTs ? { panels: { ...saved.panels, timeline: true } } : {}),
  });
  return { settings, link, camera: link.camera || loadLiveViewport(saved.home) };
}

function validTimeZone(zone) {
  if (!zone) return null;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: zone });
    return zone;
  } catch {
    return null;
  }
}

function inBounds(ac, bounds) {
  if (!bounds) return true;
  const [west, south, east, north] = bounds;
  return ac.lat >= south && ac.lat <= north && (west <= east ? ac.lon >= west && ac.lon <= east : ac.lon >= west || ac.lon <= east);
}

export default function LiveAirspace() {
  const rootRef = useRef(null);
  const focusRef = useRef(null);
  const engineRef = useRef(null);
  const { setNavHidden, setImmersive, compact } = useShell();
  const [opening] = useState(openingView);
  // The live map is a view of the application's shared map (ADR-0004): the
  // basemap and camera it starts on come from the operator's saved settings.
  const [entry] = useState(() => {
    const { baseLayer, customTemplate } = opening.settings;
    return { ...liveBasemap(baseLayer, customTemplate, liveClient.apiBase()),
      // Without turn and tilt: the engine applies those and takes them off again.
      camera: { center: opening.camera.center, zoom: opening.camera.zoom },
    };
  });
  const mapView = useMapView("live", entry);
  const { store: mapStore } = mapView;
  const [engineEpoch, setEngineEpoch] = useState(0);
  const storeRef = useRef(new Map());
  const trailsRef = useRef(new Map());
  const tracesRef = useRef(new Map());
  const knownRef = useRef(new Map());
  const viewRef = useRef(null);
  const renderRef = useRef(() => {});
  const selectRef = useRef(/** @type {(hex: string, options?: {additive?: boolean}) => void} */ (() => {}));
  const selectedRef = useRef(new Set());
  const previousRef = useRef(new Map()); // last playback position per aircraft, for headings
  const coverageRef = useRef(null);
  const togglesRef = useRef(null);
  const viewDebounceRef = useRef(null);
  const [pointer] = useState(() => createSignal(null));
  const [camera] = useState(() => createSignal({ bearing: 0, pitch: 0 }));

  const [settings, setSettings] = useState(opening.settings);
  const updateSettings = useCallback((patch) => setSettings((current) => saveSettings({ ...current, ...patch })), []);
  const timeZone = validTimeZone(settings.timeZone) || browserTimeZone();

  const { panels, filters } = settings;
  const showPanel = useCallback((/** @type {string} */ id, /** @type {boolean | undefined} */ open = undefined) => setSettings((current) => saveSettings({
    ...current, panels: togglePanel(current.panels, id, { compact, open }),
  })), [compact]);
  const setFilters = useCallback((next) => updateSettings({ filters: normalizeFilters(next) }), [updateSettings]);
  const militaryOnly = filters.military === "only";
  const [menuOpen, setMenuOpen] = useState(false);
  const [drawing, setDrawing] = useState(/** @type {number[][] | null} */ (null));

  const [toggles, setToggles] = useState({ T: false, M: false, P: false, I: false, F: false });
  const [selected, setSelected] = useState(() => new Set());
  const [fullscreen, setFullscreen] = useState(false);
  const [mapError, setMapError] = useState(null);
  const [feed, setFeed] = useState(/** @type {{status: string, reason?: string, fetchedAt?: string, count?: number, coverage?: any, source?: any}} */ ({ status: "loading" }));
  const [aircraftList, setAircraftList] = useState([]);
  const [counts, setCounts] = useState({ hidden: 0, military: 0, ground: 0 });
  const [details, setDetails] = useState({});
  const [liveStatus, setLiveStatus] = useState(null);
  const [sourceErrors, setSourceErrors] = useState(/** @type {Record<string, string>} */ ({}));
  const [youPosition, setYouPosition] = useState(null);
  const [geoError, setGeoError] = useState(null);
  const [viewVersion, setViewVersion] = useState(0);
  const resetAircraft = useCallback(() => {
    storeRef.current = new Map();
    trailsRef.current = new Map();
    previousRef.current = new Map();
  }, []);
  // The instant the map shows: the clock when live, the frame in playback.
  const clockRef = useRef(null);
  const nowOnMap = () => clockRef.current ?? Date.now();
  const drawFrameRef = useRef(/** @type {(...args: any[]) => void} */ (() => {}));
  const replay = useReplay({
    getBox: () => (viewRef.current?.bounds ? requestBox(tiltedBounds(viewRef.current)) : null),
    onFrame: (...args) => drawFrameRef.current(...args),
    onSeek: (ts) => {
      clockRef.current = ts;
      resetAircraft();
      renderRef.current();
    },
    onLive: () => {
      clockRef.current = null;
      resetAircraft();
      setFeed((f) => ({ ...f, status: "loading" }));
      renderRef.current();
    },
  });

  togglesRef.current = toggles;

  // ── rendering ──────────────────────────────────────────────────────────────
  const renderMap = useCallback(() => {
    const engine = engineRef.current;
    const view = viewRef.current;
    const reference = youPosition || view?.center || settings.home.center;
    const all = [...storeRef.current.values()].map((ac) => ({
      ...ac,
      distance_nm: ac.lat === null ? null : distanceNm(reference[1], reference[0], ac.lat, ac.lon),
    }));
    const { shown: visible, hidden } = applyFilters(all, filters, { selected, isolate: toggles.I });
    const nowMs = nowOnMap();
    const collection = aircraftFeatureCollection(visible, {
      labels: settings.labels, extended: settings.extendedLabels, ages: settings.ageLabels, nowMs, selected, units: settings.units,
    });
    engine?.setAircraft(collection);

    const trailHexes = toggles.T ? visible.map((ac) => ac.hex) : [...selected];
    const trailFeatures = [];
    const labelFeatures = [];
    const trails3d = [];
    for (const hex of trailHexes) {
      const trace = tracesRef.current.get(hex) || [];
      const live = trailsRef.current.get(hex) || [];
      const lastTrace = trace.length ? trace[trace.length - 1].t : 0;
      // A day's trace also holds what came after the instant being played.
      const points = [...trace, ...live.filter((p) => p.t > lastTrace)].filter((p) => clockRef.current === null || p.t <= nowMs);
      if (settings.mode3d) trails3d.push({ points });
      else trailFeatures.push(...trailSegments(points));
      if (settings.trackLabels && selected.has(hex) && points.length) {
        const every = Math.max(1, Math.floor(points.length / 40));
        points.forEach((point, index) => {
          if (index % every) return;
          const time = point.t ? new Date(point.t).toISOString().slice(11, 19) : "";
          labelFeatures.push({
            type: "Feature",
            properties: { alt: point.alt, label: `${formatAltitude(point.alt, settings.units)}\n${time}` },
            geometry: { type: "Point", coordinates: [point.lon, point.lat] },
          });
        });
      }
    }
    engine?.setTrails({ type: "FeatureCollection", features: trailFeatures });
    engine?.setTrackLabels(labelFeatures.length ? { type: "FeatureCollection", features: labelFeatures } : EMPTY_FC);
    if (settings.mode3d) {
      engine?.setScene3d({
        aircraft: visible.map((ac, i) => ({ ...ac, ...collection.features[i].properties })),
        trails: trails3d,
        points: labelFeatures.map((f) => ({ lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1], ...f.properties })),
      });
    }
    const inView = (ac) => inBounds(ac, view?.bounds);
    setAircraftList(visible.filter((ac) => selected.has(ac.hex) || inView(ac)));
    const counted = visible.filter(inView);
    setCounts({
      hidden: hidden.filter(inView).length,
      military: counted.filter((ac) => ac.military).length,
      ground: counted.filter((ac) => ac.alt_baro === "ground").length,
    });

    if (toggles.F && engine) {
      const target = visible.find((ac) => selected.has(ac.hex));
      if (target) engine.panTo([target.lon, target.lat]);
    }
  }, [toggles, selected, filters, settings.mode3d, settings.ageLabels, settings.labels, settings.extendedLabels, settings.units, settings.trackLabels, settings.home, youPosition]);

  renderRef.current = renderMap;
  useEffect(() => { renderMap(); }, [renderMap]);

  const remember = useCallback((rawList) => {
    for (const raw of rawList) {
      if (!raw?.hex) continue;
      const known = knownRef.current.get(raw.hex) || {};
      const next = { ...known };
      for (const field of STATIC_FIELDS) if (raw[field] !== undefined && raw[field] !== null) next[field] = raw[field];
      knownRef.current.set(raw.hex, next);
    }
  }, []);

  const ingest = useCallback((rawList, nowMs, { staleAfterMs = 60_000 } = {}) => {
    const incoming = rawList.map((raw) => normalizeAircraft({ ...knownRef.current.get(raw.hex), ...raw }, nowMs));
    storeRef.current = mergeSnapshot(storeRef.current, incoming, {
      nowMs, persistence: togglesRef.current.P, staleAfterMs,
    });
    for (const ac of incoming) appendTrailPoint(trailsRef.current, ac, ac.updated_ms);
  }, []);

  drawFrameRef.current = (frame, fields, source, { reset }) => {
    // Live aircraft never share the map with past ones.
    if (reset || clockRef.current === null) resetAircraft();
    clockRef.current = frame.t * 1000;
    const rows = frameToAircraft(frame, fields, previousRef.current, source === "adsblol" ? "adsblol" : null);
    for (const row of rows) previousRef.current.set(row.hex, { lat: row.lat, lon: row.lon, track: row.track });
    remember(rows);
    ingest(rows, clockRef.current, { staleAfterMs: 90_000 });
    renderRef.current();
  };

  // ── map engine lifecycle ───────────────────────────────────────────────────
  // No WebGL: keep the feed and aircraft list working around the home view.
  useEffect(() => {
    if (!mapView.error) return;
    const initial = loadSettings();
    const [lon, lat] = initial.home.center;
    viewRef.current = { center: [lon, lat], zoom: initial.home.zoom, bounds: [lon - 2, lat - 1.5, lon + 2, lat + 1.5] };
    setMapError(mapView.error);
    setViewVersion((v) => v + 1);
  }, [mapView.error]);

  // The engine adds its layers to the shared map while this view is showing
  // and takes them off again when the page is left; the map itself stays.
  useEffect(() => {
    if (!mapView.ready || !mapView.map) return undefined;
    const initial = opening.settings;
    let engine;
    try {
      engine = new LiveMapEngine({
        maplibregl,
        map: mapView.map,
        baseLayerId: initial.baseLayer,
        customTemplate: initial.customTemplate,
        // The shared map keeps its place between views; a link says where to go.
        viewport: opening.link.camera || { bearing: opening.camera.bearing, pitch: opening.camera.pitch },
        apiBase: liveClient.apiBase(),
        onSelect: (hex, options) => selectRef.current(hex, options),
        onViewChange: (view) => {
          viewRef.current = view;
          try {
            globalThis.localStorage?.setItem(VIEWPORT_KEY, JSON.stringify(normalizeViewport(view)));
          } catch {
            // storage unavailable; viewport simply is not remembered
          }
          renderRef.current();
          clearTimeout(viewDebounceRef.current);
          viewDebounceRef.current = setTimeout(() => setViewVersion((v) => v + 1), 400);
        },
        onCamera: camera.set,
        onPointer: pointer.set,
        onCreditsHeight: (height) => rootRef.current?.style.setProperty("--live-credits", `${height}px`),
        onSourceError: (sourceId, message) => {
          if (!sourceId) return;
          setSourceErrors((current) => (current[sourceId] === message ? current : { ...current, [sourceId]: message }));
        },
      });
    } catch (error) {
      setMapError(error);
      return undefined;
    }
    engineRef.current = engine;
    engine.setInsetOffset(insetOffset(mapStore.insets));
    const { styleError } = mapStore.getSnapshot();
    setSourceErrors(styleError ? { [STYLE_ERROR]: styleError } : {});
    viewRef.current = engine.view();
    camera.set(viewRef.current);
    setMapError(null);
    setViewVersion((v) => v + 1);
    setEngineEpoch((epoch) => epoch + 1);
    renderRef.current();
    return () => {
      clearTimeout(viewDebounceRef.current);
      engine.destroy();
      engineRef.current = null;
    };
  }, [mapView.ready, mapView.map, mapStore, opening, camera, pointer]);

  // The area the list and timeline leave free. It is reported to the map
  // as camera insets; opening either never resizes the map.
  useEffect(() => {
    const node = focusRef.current;
    if (!node) return undefined;
    const measure = () => {
      const rect = node.getBoundingClientRect();
      mapStore.setInsets({ top: rect.top, left: rect.left, right: window.innerWidth - rect.right, bottom: window.innerHeight - rect.bottom });
      engineRef.current?.setInsetOffset(insetOffset(mapStore.insets));
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(node);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [mapStore, engineEpoch]);

  // settings → engine
  const firstBase = useRef(true);
  useEffect(() => {
    if (firstBase.current) { firstBase.current = false; return; }
    setSourceErrors((current) => { const { "sw-base": _tiles, [STYLE_ERROR]: _style, ...rest } = current; return rest; });
    engineRef.current?.setBaseLayer(settings.baseLayer, settings.customTemplate);
    // The engine replaced the style itself; tell the shared map which one it is.
    mapStore.noteStyle(liveBasemap(settings.baseLayer, settings.customTemplate).styleKey);
  }, [settings.baseLayer, settings.customTemplate, mapStore]);

  useEffect(() => {
    const engine = engineRef.current;
    if (!engine) return;
    // Key-gated overlays (openAIP) stay off until the backend reports a key.
    const openaipReady = Boolean(liveStatus?.openaip?.configured);
    const wanted = new Set(settings.overlays.filter((id) => findOverlay(id)?.requires !== "openaip_key" || openaipReady));
    for (const id of [...engine.overlays]) if (!wanted.has(id)) engine.setOverlay(id, false);
    for (const id of wanted) if (!engine.overlays.has(id)) engine.setOverlay(id, true);
  }, [settings.overlays, mapError, liveStatus, engineEpoch]);

  useEffect(() => {
    const engine = engineRef.current;
    engine?.setScene3d({ exaggeration: settings.exaggeration });
    engine?.set3d(settings.mode3d);
    renderRef.current();
  }, [settings.mode3d, settings.exaggeration, engineEpoch]);
  useEffect(() => {
    engineRef.current?.setArea(drawing || filters.area || [], !drawing);
    engineRef.current?.setPickPoint(drawing && ((point) => setDrawing((points) => (points && points.length < MAX_AREA_POINTS ? [...points, point] : points))));
  }, [drawing, filters.area, engineEpoch]);
  useEffect(() => { engineRef.current?.setFeatureVisibility(settings.features); }, [settings.features, mapError, engineEpoch]);
  useEffect(() => { engineRef.current?.setDim(settings.mapDim, settings.mapDimAmount); }, [settings.mapDim, settings.mapDimAmount, mapError, engineEpoch]);
  useEffect(() => { engineRef.current?.setScaleUnit(UNIT_SYSTEMS[settings.units].scale); }, [settings.units, mapError, engineEpoch]);
  useEffect(() => {
    const center = youPosition || settings.home.center;
    engineRef.current?.setRangeRings(rangeRingCollection(center, settings.rangeRings, settings.units));
  }, [youPosition, settings.home, settings.rangeRings, settings.units, mapError, engineEpoch]);
  useEffect(() => { engineRef.current?.setYourPosition(youPosition); }, [youPosition, mapError, engineEpoch]);

  // backend feed configuration (openAIP key present?)
  useEffect(() => {
    const controller = new AbortController();
    liveClient.status({ signal: controller.signal }).then(setLiveStatus).catch(() => setLiveStatus(null));
    return () => controller.abort();
  }, []);

  // "Your position": browser geolocation, only while the layer is enabled.
  useEffect(() => {
    if (!settings.features.yourPosition || typeof navigator === "undefined" || !navigator.geolocation) return undefined;
    const id = navigator.geolocation.watchPosition(
      (position) => { setGeoError(null); setYouPosition([position.coords.longitude, position.coords.latitude]); },
      (error) => setGeoError(error.message || "Location unavailable"),
      { enableHighAccuracy: false, maximumAge: 60_000, timeout: 20_000 },
    );
    return () => navigator.geolocation.clearWatch(id);
  }, [settings.features.yourPosition]);

  // ── live polling ───────────────────────────────────────────────────────────
  useEffect(() => {
    if (replay.active) return undefined;
    let cancelled = false;
    let timer = null;
    let controller = null;
    const tick = async () => {
      const view = viewRef.current;
      if (!view?.bounds || (typeof document !== "undefined" && document.hidden)) {
        timer = setTimeout(tick, 1000);
        return;
      }
      controller = new AbortController();
      try {
        const selectedHexes = [...selectedRef.current];
        const response = await liveClient.aircraft(requestBox(tiltedBounds(view)), {
          // Inside the monitored area the filter runs here, so that it can say
          // how many it hides. Elsewhere the feeds can list military worldwide.
          military: militaryOnly && coverageRef.current !== null && coverageRef.current !== "monitored_area", hexes: selectedHexes, signal: controller.signal,
        });
        if (cancelled || clockRef.current !== null) return; // playback began meanwhile
        coverageRef.current = response.coverage?.mode ?? coverageRef.current;
        if (response.status === "available") {
          remember(response.aircraft);
          ingest(response.aircraft, Date.now());
        }
        setFeed({
          status: response.status, reason: response.reason, fetchedAt: response.fetched_at_utc,
          count: response.count, coverage: response.coverage, source: response.source,
        });
        renderRef.current();
      } catch (error) {
        if (error?.name === "AbortError" || cancelled) return;
        setFeed({ status: "error", reason: error.message || "Live feed request failed" });
        renderRef.current(); // positions keep ageing while no feed answers
      }
      if (!cancelled) timer = setTimeout(tick, settings.refreshS * 1000);
    };
    tick();
    return () => {
      cancelled = true;
      controller?.abort();
      clearTimeout(timer);
    };
  }, [replay.active, militaryOnly, settings.refreshS, viewVersion, ingest, remember]);

  // ── selection ──────────────────────────────────────────────────────────────
  selectedRef.current = selected;
  const select = useCallback((hex, { additive = false } = {}) => {
    setSelected((current) => {
      if (!hex) return togglesRef.current.M || togglesRef.current.I ? current : new Set();
      const multi = togglesRef.current.M || additive;
      if (multi) {
        const next = new Set(current);
        if (next.has(hex)) next.delete(hex);
        else next.add(hex);
        return next;
      }
      return current.size === 1 && current.has(hex) ? new Set() : new Set([hex]);
    });
  }, []);
  selectRef.current = select;

  // Load the full trace and the route for each newly selected aircraft.
  useEffect(() => {
    const controller = new AbortController();
    const replayDay = clockRef.current === null ? undefined : new Date(clockRef.current).toISOString().slice(0, 10);
    for (const hex of selected) {
      if (details[hex]?.traceFor === (replayDay || "live")) continue;
      setDetails((current) => ({ ...current, [hex]: { ...current[hex], traceFor: replayDay || "live", traceStatus: "loading…", routeStatus: "loading" } }));
      liveClient.trace(hex, { date: replayDay, signal: controller.signal })
        .then((response) => {
          remember([{ hex, t: response.type, r: response.registration, desc: response.description, ownOp: response.operator, dbFlags: response.db_flags }]);
          const points = (response.points || []).map((p) => ({ lat: p.lat, lon: p.lon, alt: p.alt_baro, t: p.t * 1000, new_leg: p.new_leg, stale: p.stale }));
          tracesRef.current.set(hex, points);
          setDetails((current) => ({ ...current, [hex]: { ...current[hex], traceStatus: response.status === "available" ? `${points.length} points` : response.reason || response.status } }));
          renderRef.current();
        })
        .catch((error) => {
          if (error?.name !== "AbortError") setDetails((current) => ({ ...current, [hex]: { ...current[hex], traceStatus: error.message } }));
        });
      const ac = storeRef.current.get(hex);
      if (ac?.flight && ac.lat !== null) {
        liveClient.routes([{ callsign: ac.flight, lat: ac.lat, lng: ac.lon }], { signal: controller.signal })
          .then((response) => {
            const match = (response.routes || []).find((r) => String(r.callsign).toUpperCase() === ac.flight.toUpperCase());
            const route = match?.route ? `${match.route}${match.cities ? ` (${match.cities})` : ""}` : null;
            setDetails((current) => ({ ...current, [hex]: { ...current[hex], route: route || (response.status === "available" ? "unknown" : response.reason), routeStatus: "done" } }));
          })
          .catch(() => setDetails((current) => ({ ...current, [hex]: { ...current[hex], routeStatus: "done" } })));
      } else {
        setDetails((current) => ({ ...current, [hex]: { ...current[hex], routeStatus: "done" } }));
      }
    }
    return () => controller.abort();
    // details is intentionally read, not watched: it is what this effect writes.
  }, [selected, replay.active]);

  // ── playback ───────────────────────────────────────────────────────────────
  // A link with a time opens in playback; a moved map asks for its new area.
  const { seek, reload } = replay;
  useEffect(() => {
    if (opening.link.replayTs) seek(opening.link.replayTs);
  }, [opening, seek]);
  const replayViewRef = useRef(viewVersion);
  useEffect(() => {
    if (replayViewRef.current === viewVersion) return;
    replayViewRef.current = viewVersion;
    reload();
  }, [viewVersion, reload]);

  // ── the view in the page address ───────────────────────────────────────────
  const addressRef = useRef(/** @type {() => string} */ (() => ""));
  addressRef.current = () => encodeView({
    view: viewRef.current, baseLayer: settings.baseLayer, overlays: settings.overlays,
    mode3d: settings.mode3d, filters, replayTs: replay.active ? replay.ts : null,
  });
  useEffect(() => {
    const path = window.location.pathname;
    const timer = setInterval(() => {
      const query = addressRef.current();
      if (viewRef.current && window.location.pathname === path && window.location.search !== `?${query}`) {
        window.history.replaceState(window.history.state, "", `${path}?${query}`);
      }
    }, ADDRESS_EVERY_MS);
    return () => clearInterval(timer);
  }, []);

  // ── buttons ────────────────────────────────────────────────────────────────
  const resetMap = useCallback(() => {
    engineRef.current?.flyTo(settings.home.center, settings.home.zoom);
    setSelected(new Set());
    setToggles((t) => ({ ...t, F: false, I: false }));
  }, [settings.home]);

  const followRandom = useCallback(() => {
    const candidates = aircraftList.filter((ac) => !ac.stale && ac.alt_baro !== "ground");
    const pool = candidates.length ? candidates : aircraftList;
    if (!pool.length) return;
    const pick = pool[Math.floor(Math.random() * pool.length)];
    setSelected(new Set([pick.hex]));
    setToggles((t) => ({ ...t, F: true }));
    engineRef.current?.flyTo([pick.lon, pick.lat]);
  }, [aircraftList]);

  const press = useCallback((id) => {
    switch (id) {
      case "U": setFilters({ ...filters, military: militaryOnly ? "any" : "only" }); break;
      case "H": resetMap(); break;
      case "T": setToggles((t) => ({ ...t, T: !t.T })); break;
      case "L": updateSettings({ labels: !settings.labels }); break;
      case "O": updateSettings({ extendedLabels: !settings.extendedLabels, labels: settings.labels || !settings.extendedLabels }); break;
      case "K": updateSettings({ trackLabels: !settings.trackLabels }); break;
      case "M": setToggles((t) => ({ ...t, M: !t.M })); break;
      case "P": setToggles((t) => ({ ...t, P: !t.P })); break;
      case "I": setToggles((t) => ({ ...t, I: !t.I })); break;
      case "R": followRandom(); break;
      case "F": setToggles((t) => ({ ...t, F: !t.F })); break;
      default: break;
    }
  }, [filters, followRandom, militaryOnly, resetMap, setFilters, settings.extendedLabels, settings.labels, settings.trackLabels, updateSettings]);

  const activeButtons = {
    U: militaryOnly, T: toggles.T, L: settings.labels, O: settings.extendedLabels, K: settings.trackLabels,
    M: toggles.M, P: toggles.P, I: toggles.I, F: toggles.F,
  };

  // fullscreen (Fullscreen API, CSS fallback where it is missing, e.g. iPhone)
  const fullscreenSupported = typeof document !== "undefined" && Boolean(document.fullscreenEnabled);
  const toggleFullscreen = useCallback(() => {
    if (fullscreenSupported) {
      // The map is the application's shared backdrop, so the whole document goes
      // fullscreen; the frame hides its navigation while it is.
      if (document.fullscreenElement) document.exitFullscreen?.();
      else document.documentElement.requestFullscreen?.().catch(() => setFullscreen((f) => !f));
    } else {
      setFullscreen((f) => !f);
    }
  }, [fullscreenSupported]);
  useEffect(() => {
    if (!fullscreenSupported) return undefined;
    const onChange = () => setFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, [fullscreenSupported]);
  useEffect(() => {
    setNavHidden(fullscreen);
    return () => setNavHidden(false);
  }, [fullscreen, setNavHidden]);

  // keyboard shortcuts (same letters as the buttons)
  useEffect(() => {
    const onKey = (event) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const tag = event.target?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || event.target?.isContentEditable) return;
      const key = event.key.toUpperCase();
      if ("UHTLOKMPIRF".includes(key) && key.length === 1) press(key);
      else if (key === "Y") showPanel("timeline");
      else if (key === "D") updateSettings({ mode3d: !settings.mode3d });
      else if (key === "N") engineRef.current?.northUp();
      else if (key === "B") updateSettings({ mapDim: !settings.mapDim });
      else if (key === "ESCAPE") { setSelected(new Set()); setDrawing(null); setMenuOpen(false); }
      else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [press, showPanel, settings.mapDim, settings.mode3d, updateSettings]);

  const status = useMemo(() => {
    if (mapError) return { tone: "error", text: `Map unavailable: ${mapError.message}` };
    if (replay.active) return { tone: "replay", text: `REPLAY · ${aircraftList.length} aircraft` };
    if (feed.status === "available") {
      const partial = feed.coverage && feed.coverage.complete === false;
      return { tone: partial ? "warn" : "live", text: `LIVE${militaryOnly ? " · MIL" : ""} · ${aircraftList.length} aircraft${partial ? " · zoom in for full coverage" : ""}` };
    }
    if (feed.status === "loading") return { tone: "muted", text: "Connecting to the live feeds…" };
    return { tone: "error", text: `Live feed unavailable: ${feed.reason || feed.status}` };
  }, [mapError, replay.active, feed, aircraftList.length, militaryOnly]);

  const selectedHex = [...selected][0];
  const selectedAc = selectedHex ? aircraftList.find((ac) => ac.hex === selectedHex) || storeRef.current.get(selectedHex) : null;
  const card = selectedAc && (
    <AircraftCard
      ac={selectedAc}
      details={details[selectedAc.hex]}
      units={settings.units}
      nowMs={nowOnMap()}
      replaySource={replay.active ? replay.source : null}
      onClear={() => setSelected(new Set())}
      following={toggles.F}
      onFollow={() => setToggles((t) => ({ ...t, F: !t.F }))}
      isolating={toggles.I}
      onIsolate={() => setToggles((t) => ({ ...t, I: !t.I }))}
    />
  );
  const problem = replay.error ? `Playback: ${replay.error}` : sourceErrors[STYLE_ERROR] ? `Map background could not be loaded: ${sourceErrors[STYLE_ERROR]}`
    : settings.mode3d && sourceErrors[LAYER_3D_ERROR] ? `3D drawing failed: ${sourceErrors[LAYER_3D_ERROR]}`
      : settings.mode3d && sourceErrors[TERRAIN_ERROR] ? `Terrain incomplete: ${sourceErrors[TERRAIN_ERROR]}` : null;
  const setBaseLayer = (id) => {
    updateSettings({ baseLayer: id });
    const minzoom = findBaseLayer(id)?.minzoom || 0;
    const view = viewRef.current;
    // Charts have no tiles when zoomed far out; go to where they start.
    if (view && view.zoom < minzoom) engineRef.current?.flyTo(view.center, minzoom);
  };
  const startDrawing = () => {
    if (compact) showPanel("filters", false);
    setDrawing([]);
  };

  return (
    <div
      ref={rootRef}
      className="pointer-events-none relative flex h-full w-full"
      data-testid="live-airspace"
    >
      <h1 className="sr-only">Live Airspace</h1>
      <div className="flex min-w-0 flex-1 flex-col">
        {/* The map is the shared full-window backdrop behind this page. This
            element only marks the area the page's own chrome leaves free. */}
        <div ref={focusRef} className="relative min-h-0 flex-1" data-testid="live-map-focus">
          {mapError && (
            <div className="pointer-events-auto absolute inset-0 flex items-center justify-center p-6 text-center text-sm text-slate-200">
              <div className="max-w-md rounded-lg border border-red-400/40 bg-slate-900/90 p-4">
                <p className="font-semibold">The interactive map could not start.</p>
                <p className="mt-1 text-slate-400">{mapError.message}. The map needs WebGL; the aircraft list (sidebar) still updates from the live feed around the home position.</p>
              </div>
            </div>
          )}
          {drawing && (
            <AreaDrawing
              count={drawing.length}
              onDone={() => { setFilters({ ...filters, area: drawing }); setDrawing(null); }}
              onUndo={() => setDrawing((points) => points.slice(0, -1))}
              onCancel={() => setDrawing(null)}
            />
          )}

          <div className="absolute bottom-[calc(var(--live-credits,0px)+2.25rem)] left-2 top-14 z-20 flex max-w-[calc(100%-4.5rem)] flex-col items-start gap-1.5 max-md:top-24">
            {card && panels.card && !panels.list && (
              <div className="pointer-events-auto min-h-0 w-72 max-w-full overflow-y-auto rounded-md border border-white/10 bg-[#1b2130]/95 p-3 shadow-xl scrollbar-thin" data-testid="live-card">
                {card}
              </div>
            )}
            <div className="mt-auto flex max-w-full shrink-0 flex-col items-start gap-1.5">
            {panels.cursor && !mapError && (
              <CursorReadout pointer={pointer} center={viewRef.current?.center} home={settings.home.center} units={settings.units} />
            )}
            <BasemapSwitch baseLayer={settings.baseLayer} onChange={setBaseLayer} />
            {(panels.strip || replay.active || status.tone === "error" || problem || counts.hidden > 0) && (
              <StatusStrip
                status={status}
                counts={counts}
                showDetails={panels.strip}
                replay={replay}
                timeZone={timeZone}
                onLive={replay.goLive}
                onClearFilters={() => setFilters(NO_FILTERS)}
                scale3d={settings.mode3d ? settings.exaggeration : null}
                problem={problem}
              />
            )}
            </div>
          </div>

          <div className="pointer-events-none absolute bottom-[calc(var(--live-credits,0px)+0.5rem)] left-2 right-14 top-2 z-30 flex flex-col items-end gap-2">
            <TopButtons
              active={activeButtons}
              onPress={press}
              panels={panels}
              onPanel={showPanel}
              filterCount={activeFilterCount(filters)}
              menuOpen={menuOpen}
              onMenu={() => setMenuOpen((open) => !open)}
              mode3d={settings.mode3d}
              on3d={() => updateSettings({ mode3d: !settings.mode3d })}
              camera={camera}
              onNorth={() => engineRef.current?.northUp()}
            />
            <div className="flex min-h-0 max-w-full flex-col items-end gap-2 overflow-y-auto scrollbar-thin" data-testid="live-panels">
              {menuOpen && <PanelsMenu panels={panels} onToggle={showPanel} onMapOnly={() => { setMenuOpen(false); setImmersive(true); }} onClose={() => setMenuOpen(false)} />}
              {panels.filters && (
                <FiltersPanel filters={filters} onChange={setFilters} shown={aircraftList.length} hidden={counts.hidden} onDrawArea={startDrawing} onClose={() => showPanel("filters", false)} />
              )}
              {panels.layers && (
                <LayerMenu
                  settings={settings}
                  onChange={(patch) => (patch.baseLayer ? (updateSettings(patch), setBaseLayer(patch.baseLayer)) : updateSettings(patch))}
                  onClose={() => showPanel("layers", false)}
                  openaipConfigured={Boolean(liveStatus?.openaip?.configured)}
                  sourceErrors={sourceErrors}
                  geoError={geoError}
                />
              )}
              {panels.sources && <SourcesPanel onClose={() => showPanel("sources", false)} />}
              {panels.settings && (
                <SettingsPanel
                  settings={settings}
                  timeZone={timeZone}
                  onChange={updateSettings}
                  onClose={() => showPanel("settings", false)}
                  onSetHome={() => {
                    const view = viewRef.current;
                    if (view) updateSettings({ home: { center: view.center, zoom: view.zoom } });
                  }}
                  onReset={() => setSettings(saveSettings({ ...DEFAULT_SETTINGS }))}
                />
              )}
            </div>
          </div>

          <SideButtons
            active={activeButtons}
            onPress={press}
            showLetters={panels.tools}
            sidebarOpen={panels.list}
            onSidebar={() => showPanel("list")}
            fullscreen={fullscreen}
            onFullscreen={toggleFullscreen}
            settingsOpen={panels.settings}
            onSettings={() => showPanel("settings")}
            onZoom={(delta) => engineRef.current?.zoomBy(delta)}
          />
        </div>

        {/* The timeline takes the bottom edge; the map continues behind it. */}
        {panels.timeline && <Timeline replay={replay} timeZone={timeZone} onClose={() => showPanel("timeline", false)} />}
      </div>

      {panels.list && (
        <div className="pointer-events-auto absolute inset-0 z-40 md:static md:z-auto md:h-full">
          <button type="button" onClick={() => showPanel("list", false)} className="absolute right-2 top-2 z-50 rounded border border-white/20 bg-slate-800 px-2 py-0.5 text-xs text-white md:hidden">Close</button>
          <AircraftSidebar
            aircraft={aircraftList}
            selected={selected}
            units={settings.units}
            onSelect={select}
            feed={feed}
            mode={replay.active ? "replay" : "live"}
            replaySource={replay.active ? replay.source : null}
            card={panels.card ? card : null}
          />
        </div>
      )}
    </div>
  );
}
