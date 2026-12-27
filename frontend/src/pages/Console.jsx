import React, { useCallback, useEffect, useMemo, useReducer, useState } from "react";
import { Crosshair, Layers3, LocateFixed, Map as MapIcon, RotateCcw, ShieldCheck } from "lucide-react";
import DiagnosticNoticeBanner from "@/components/skywatcher/DiagnosticNoticeBanner";
import MapRuntime from "@/components/skywatcher/MapRuntime";
import MapViewFrame from "@/components/overlay/MapViewFrame";
import { useMapView } from "@/map/SharedMap";
import { defaultBasemapFor } from "@/map/views";
import { federation } from "@/api/federationClient";
import { capabilityReason, capabilityTone, indexCapabilities, isCapabilityEnabled } from "@/console/capabilityGate";
import { getBasemap, listBasemaps, LOCAL_BLANK_STYLE_ID } from "@/console/basemapRegistry";
import { LAYER_REGISTRY } from "@/console/layerRegistry";
import { EMPTY_SELECTION, selectionReducer } from "@/console/selectionState";
import { DEFAULT_VIEWPORT, loadViewport, normalizeViewport, saveViewport } from "@/console/viewportState";

const toneClass = {
  success: "border-emerald-400/30 bg-emerald-400/10 text-emerald-300",
  warning: "border-amber-400/30 bg-amber-400/10 text-amber-300",
  muted: "border-border bg-secondary/50 text-muted-foreground",
};

// Console view of the shared map (ADR-0002, ADR-0004). Offline by rule: the
// view switches the map to the local blank basemap and the shared map store
// refuses any style that references a network resource while it is showing.
export default function Console() {
  // The saved console viewport is used when this view creates the map; coming
  // from another view, the camera stays where the operator left it.
  const [entry] = useState(() => ({ ...defaultBasemapFor("console"), camera: loadViewport() }));
  const mapView = useMapView("console", entry);
  const [capabilities, setCapabilities] = useState(null);
  const [capabilityError, setCapabilityError] = useState(null);
  const [runtimeError, setRuntimeError] = useState(null);
  const [basemapId, setBasemapId] = useState(LOCAL_BLANK_STYLE_ID);
  const [viewport, setViewport] = useState(() => loadViewport());
  const [selection, dispatchSelection] = useReducer(selectionReducer, EMPTY_SELECTION);
  const [layerVisibility, setLayerVisibility] = useState(() => Object.fromEntries(LAYER_REGISTRY.map((layer) => [layer.id, layer.defaultVisible])));

  useEffect(() => {
    const controller = new AbortController();
    federation.request("/console/capabilities", { signal: controller.signal })
      .then(setCapabilities)
      .catch((error) => {
        if (error?.name !== "AbortError") setCapabilityError(error);
      });
    return () => controller.abort();
  }, []);

  const capabilityIndex = useMemo(() => indexCapabilities(capabilities), [capabilities]);
  const mapEnabled = isCapabilityEnabled(capabilityIndex, "map_navigation");
  const geolocationEnabled = isCapabilityEnabled(capabilityIndex, "geolocation")
    && typeof navigator !== "undefined"
    && Boolean(navigator.geolocation);

  const onViewportChange = useCallback((next) => {
    setViewport(next);
    saveViewport(next);
  }, []);
  const onSelectionChange = useCallback((action) => dispatchSelection(action), []);
  const onRuntimeError = useCallback((error) => setRuntimeError(error), []);

  const resetViewport = () => {
    const next = { ...DEFAULT_VIEWPORT, center: [...DEFAULT_VIEWPORT.center] };
    setViewport(next);
    saveViewport(next);
    setRuntimeError(null);
    mapView.map?.jumpTo(normalizeViewport(next));
  };

  const basemaps = listBasemaps();
  const basemap = getBasemap(basemapId);

  const blocked = !mapEnabled || runtimeError || mapView.error;
  const blockedReason = runtimeError?.message || mapView.error?.message || capabilityError?.message || capabilityReason(capabilityIndex, "map_navigation");

  const viewportPanel = () => (
    <dl className="space-y-2 font-mono text-xs">
      <div className="flex justify-between gap-3"><dt className="text-muted-foreground">Longitude</dt><dd>{viewport.center[0].toFixed(5)}</dd></div>
      <div className="flex justify-between gap-3"><dt className="text-muted-foreground">Latitude</dt><dd>{viewport.center[1].toFixed(5)}</dd></div>
      <div className="flex justify-between gap-3"><dt className="text-muted-foreground">Zoom</dt><dd>{viewport.zoom.toFixed(2)}</dd></div>
      <div className="flex justify-between gap-3"><dt className="text-muted-foreground">Bearing</dt><dd>{viewport.bearing.toFixed(1)}°</dd></div>
      <div className="flex justify-between gap-3"><dt className="text-muted-foreground">Pitch</dt><dd>{viewport.pitch.toFixed(1)}°</dd></div>
    </dl>
  );

  const selectionPanel = () => (
    <div className="space-y-2 text-xs">
      <p className="text-muted-foreground">Click the map to create a local coordinate selection.</p>
      <p className="font-mono text-foreground">
        {selection.coordinate ? `${selection.coordinate[1].toFixed(5)}, ${selection.coordinate[0].toFixed(5)}` : "No selection"}
      </p>
      {selection.coordinate && (
        <button onClick={() => dispatchSelection({ type: "clear" })} className="rounded-md border border-border bg-secondary px-2 py-1 text-[10px] text-foreground">Clear selection</button>
      )}
    </div>
  );

  const layersPanel = () => (
    <div className="space-y-2">
      {LAYER_REGISTRY.map((layer) => {
        const enabled = isCapabilityEnabled(capabilityIndex, layer.capabilityId);
        return (
          <label key={layer.id} className="flex items-center justify-between gap-3 rounded-md border border-border bg-secondary/30 px-2.5 py-2 text-xs">
            <span>
              <span className="block text-foreground">{layer.label}</span>
              {layer.capabilityId && <span className="font-mono text-[9px] text-muted-foreground">{layer.capabilityId}</span>}
            </span>
            <input
              type="checkbox"
              checked={Boolean(layerVisibility[layer.id])}
              disabled={!enabled}
              onChange={(event) => setLayerVisibility((current) => ({ ...current, [layer.id]: event.target.checked }))}
              aria-label={`Toggle ${layer.label}`}
            />
          </label>
        );
      })}
    </div>
  );

  const runtimePanel = () => (
    <div className="space-y-2 text-xs">
      {["map_navigation", "geolocation", "basemap_controls"].map((id) => {
        const entryFor = capabilityIndex[id];
        const tone = capabilityTone(entryFor?.status);
        return (
          <div key={id} className={`rounded-md border px-2.5 py-2 ${toneClass[tone]}`}>
            <div className="flex justify-between gap-2"><span className="font-mono">{id}</span><span>{entryFor?.status || "unreported"}</span></div>
            <p className="mt-1 text-[10px] opacity-80">{entryFor?.reason || "Awaiting capability report."}</p>
          </div>
        );
      })}
      <p className="font-mono text-[10px] text-muted-foreground">browser_geolocation={String(geolocationEnabled)}</p>
      <div className="rounded-md border border-border bg-[hsl(220_34%_6%)] px-2.5 py-2 text-[10px] text-muted-foreground">
        <p>{basemap.attribution}</p>
        <p className="mt-1 font-mono">network_required={String(basemap.networkRequired)} · provider_keys={String(basemap.providerKeysRequired)}</p>
      </div>
    </div>
  );

  return (
    <MapViewFrame
      viewId="console"
      title="Interactive Airspace Console"
      subtitle="Capability-gated MapLibre runtime with an offline diagnostic baseline"
      icon={MapIcon}
      actions={(
        <>
          <span className={`hidden rounded-full border px-2.5 py-1 font-mono text-[10px] sm:inline ${mapEnabled ? toneClass.success : toneClass.muted}`}>
            {mapEnabled ? "MAP RUNTIME AVAILABLE" : "MAP RUNTIME GATED"}
          </span>
          <select
            value={basemapId}
            onChange={(event) => setBasemapId(event.target.value)}
            className="h-8 rounded-md border border-border bg-secondary px-2 text-xs text-foreground"
            aria-label="Basemap"
          >
            {basemaps.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
          <button type="button" onClick={resetViewport} className="flex h-8 items-center gap-1.5 rounded-md border border-border bg-secondary px-2 text-xs text-foreground hover:bg-secondary/70">
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" /> Reset
          </button>
        </>
      )}
      notice={(
        <>
          <DiagnosticNoticeBanner compact />
          {blocked && (
            <div className="mt-2 rounded-lg border border-amber-400/30 bg-amber-400/8 px-3 py-2 text-xs text-amber-200" role="status">
              {blockedReason}
            </div>
          )}
        </>
      )}
      panels={[
        { id: "viewport", label: "Viewport", icon: Crosshair, render: viewportPanel },
        { id: "selection", label: "Selection", icon: LocateFixed, render: selectionPanel },
        { id: "layers", label: "Layer registry", icon: Layers3, defaultOpen: true, render: layersPanel },
        { id: "runtime", label: "Runtime", icon: ShieldCheck, render: runtimePanel },
      ]}
    >
      {!blocked && (
        <MapRuntime
          map={mapView.map}
          ready={mapView.ready}
          capabilityIndex={capabilityIndex}
          basemapId={basemapId}
          selection={selection}
          layerVisibility={layerVisibility}
          onViewportChange={onViewportChange}
          onSelectionChange={onSelectionChange}
          onRuntimeError={onRuntimeError}
        />
      )}
    </MapViewFrame>
  );
}
