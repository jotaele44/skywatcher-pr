import { useEffect, useRef } from "react";
import { maplibregl } from "@/map/maplibre";
import { createMapRuntime } from "@/console/mapRuntimeAdapter";
import { viewportFromMap } from "@/console/viewportState";

// Console runtime on the application's shared map (ADR-0004).
//
// Renders nothing: the map is the full-window backdrop owned by the frame.
// While the console view is ready this adds the capability-gated console
// layers and controls to it, and takes them off again on the way out.
export default function MapRuntime({
  map,
  ready,
  capabilityIndex,
  basemapId,
  selection,
  layerVisibility,
  onViewportChange,
  onSelectionChange,
  onRuntimeError,
}) {
  const runtimeRef = useRef(null);
  const selectionRef = useRef(selection);
  const layerVisibilityRef = useRef(layerVisibility);

  selectionRef.current = selection;
  layerVisibilityRef.current = layerVisibility;

  useEffect(() => {
    if (!map || !ready) return undefined;
    try {
      runtimeRef.current = createMapRuntime({
        maplibregl,
        map,
        capabilityIndex,
        basemapId,
        selection: selectionRef.current,
        layerVisibility: layerVisibilityRef.current,
        onViewportChange,
        onSelectionChange,
      });
    } catch (error) {
      onRuntimeError?.(error);
      return undefined;
    }
    // The camera is shared between views: report where the map already is.
    onViewportChange?.(viewportFromMap(map));

    return () => {
      runtimeRef.current?.destroy();
      runtimeRef.current = null;
    };
  }, [map, ready, basemapId, capabilityIndex, onRuntimeError, onSelectionChange, onViewportChange]);

  useEffect(() => {
    runtimeRef.current?.updateSelection(selection);
  }, [selection]);

  useEffect(() => {
    for (const [layerId, visible] of Object.entries(layerVisibility)) {
      runtimeRef.current?.setLayerVisibility(layerId, visible);
    }
  }, [layerVisibility]);

  return null;
}
