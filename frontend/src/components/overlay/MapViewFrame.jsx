import React, { useCallback, useLayoutEffect, useRef } from "react";
import { useSharedMap } from "@/map/SharedMap";
import { NO_INSETS } from "@/map/sharedMapStore";
import { OverlayPanel, OverlayToggle } from "@/components/overlay/overlayParts";
import { useFederationOverlayLayout as useOverlayLayout } from "@pr-federation/react";
import { useShell } from "./ShellContext";

/**
 * Chrome of one map view, laid over the shared full-window map.
 *
 * The frame fills the area the application frame leaves free and never takes
 * pointer events itself, so the map stays interactive between its parts:
 *
 *   bar     the view's title and one toggle per panel (declared once, here)
 *   focus   the free area; the camera keeps targets centred in it
 *   side    narrow panels (filters, layers, tools)
 *   bottom  wide panels (tables); one at a time
 *
 * `noticeUnless`: id of a panel that shows the same notice in full.
 * `panels`: [{ id, label, icon, placement: "side" | "bottom", render, keepMounted, defaultOpen }]
 */
export default function MapViewFrame({ viewId, title, subtitle = "", icon: Icon = null, panels = [], notice = null, noticeUnless = "", actions = null, children = null, toolSlots = false }) {
  const { store, error: mapError } = useSharedMap();
  const { compact, immersive } = useShell();
  const sideIds = panels.filter((panel) => panel.placement !== "bottom").map((panel) => panel.id);
  const bottomIds = panels.filter((panel) => panel.placement === "bottom").map((panel) => panel.id);
  const defaultOpen = panels.filter((panel) => panel.defaultOpen).map((panel) => panel.id);
  const side = useOverlayLayout(`skywatcher.overlay.${viewId}.side`, sideIds, { exclusive: compact, defaultOpen });
  const bottom = useOverlayLayout(`skywatcher.overlay.${viewId}.bottom`, bottomIds, { exclusive: true, defaultOpen });
  const layoutFor = (panel) => (panel.placement === "bottom" ? bottom : side);
  const focusRef = useRef(null);
  // A notice that an open panel already shows in full is not repeated above it.
  const noticePanel = panels.find((panel) => panel.id === noticeUnless);
  const showNotice = Boolean(notice) && !(noticePanel && layoutFor(noticePanel).isOpen(noticePanel.id));

  // Phones show one sheet at a time across both groups.
  const toggle = (panel) => {
    const layout = layoutFor(panel);
    if (compact && !layout.isOpen(panel.id)) (panel.placement === "bottom" ? side : bottom).closeAll();
    layout.toggle(panel.id);
  };

  // Report the free area to the map as insets (never as a resize).
  useLayoutEffect(() => {
    const node = focusRef.current;
    if (!node) return undefined;
    let active = true;
    const measure = () => {
      if (!active) return;
      if (immersive) {
        store.setInsets(NO_INSETS);
        return;
      }
      const rect = node.getBoundingClientRect();
      store.setInsets({
        top: rect.top,
        left: rect.left,
        right: window.innerWidth - rect.right,
        bottom: window.innerHeight - rect.bottom,
      });
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(node);
    window.addEventListener("resize", measure);
    return () => {
      active = false;
      observer?.disconnect();
      window.removeEventListener("resize", measure);
      // The frame owns these insets only while mounted. The persistent map
      // survives navigation, so an unframed view must not inherit our rails.
      store.setInsets(NO_INSETS);
    };
  }, [store, immersive]);

  // Slots the shared evidence tools render their toggles and panels into.
  const toggleSlot = useRef(null);
  const panelSlot = useRef(null);
  const publish = useCallback(() => {
    if (toolSlots) store.setSlots({ toggles: toggleSlot.current, panels: panelSlot.current });
  }, [store, toolSlots]);
  const setToggleSlot = useCallback((node) => { toggleSlot.current = node; publish(); }, [publish]);
  const setPanelSlot = useCallback((node) => { panelSlot.current = node; publish(); }, [publish]);
  useLayoutEffect(() => () => { if (toolSlots) store.setSlots({ toggles: null, panels: null }); }, [store, toolSlots]);

  const anySide = side.anyOpen;
  return (
    <div className="map-frame" data-view={viewId} data-compact={compact ? "true" : "false"}>
      <header className="map-frame-bar">
        <div className="map-frame-title">
          {Icon && <Icon className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" />}
          <div className="min-w-0">
            <h1 className="truncate text-sm font-bold tracking-tight text-foreground">{title}</h1>
            {subtitle && <p className="hidden truncate text-[10px] text-muted-foreground lg:block">{subtitle}</p>}
          </div>
        </div>
        <div className="map-frame-toggles scrollbar-thin" role="group" aria-label={`${title} panels`}>
          {panels.map((panel) => (
            <OverlayToggle
              key={panel.id}
              id={panel.id}
              label={panel.label}
              icon={panel.icon}
              open={layoutFor(panel).isOpen(panel.id)}
              onToggle={() => toggle(panel)}
            />
          ))}
          {toolSlots && <div ref={setToggleSlot} className="contents" data-slot="map-tool-toggles" />}
        </div>
        {actions && <div className="map-frame-actions">{actions}</div>}
      </header>
      {(showNotice || mapError) && (
        <div className="map-frame-notice">
          {showNotice && notice}
          {mapError && (
            <div className="rounded-lg border border-red-400/40 bg-slate-900/90 px-3 py-2 text-xs text-slate-200" role="alert">
              <span className="font-semibold">The interactive map could not start.</span> {mapError.message}. The map needs WebGL; the panels of this view still work.
            </div>
          )}
        </div>
      )}

      <div ref={focusRef} className="map-frame-focus" aria-hidden="true" />

      <aside className="map-frame-side scrollbar-thin" data-open={anySide ? "true" : "false"} aria-label={`${title} side panels`}>
        {panels.filter((panel) => panel.placement !== "bottom").map((panel) => (
          <OverlayPanel key={panel.id} id={panel.id} title={panel.label} open={side.isOpen(panel.id)} onClose={() => side.close(panel.id)} keepMounted={panel.keepMounted !== false} bodyClassName={panel.bodyClassName}>
            {panel.render()}
          </OverlayPanel>
        ))}
        {toolSlots && <div ref={setPanelSlot} className="contents" data-slot="map-tool-panels" />}
      </aside>

      <div className="map-frame-bottom" data-open={bottom.anyOpen ? "true" : "false"}>
        {panels.filter((panel) => panel.placement === "bottom").map((panel) => (
          <OverlayPanel key={panel.id} id={panel.id} title={panel.label} open={bottom.isOpen(panel.id)} onClose={() => bottom.close(panel.id)} keepMounted={panel.keepMounted !== false} className="map-frame-panel-wide" bodyClassName={panel.bodyClassName}>
            {panel.render()}
          </OverlayPanel>
        ))}
      </div>
      {children}
    </div>
  );
}
