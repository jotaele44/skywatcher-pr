import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { maplibregl } from "@/map/maplibre";
import "maplibre-gl/dist/maplibre-gl.css";
import { Eye, Maximize2, Menu, PanelLeftClose, PanelLeftOpen, X } from "lucide-react";
import Sidebar from "./Sidebar";
import TopStatusStrip from "./TopStatusStrip";
import PuertoRicoMapShell from "./PuertoRicoMapShell";
import { scrollRegion } from "@/lib/scrollRegion";
import { SharedMapHost, SharedMapProvider, inertProps } from "@/map/SharedMap";
import { mapViewForPath } from "@/map/views";
import { ShellContext } from "@/components/overlay/ShellContext";

const NAV_COLLAPSED_KEY = "skywatcher.shell.nav.collapsed";
const COMPACT_QUERY = "(max-width: 767px)";

function readFlag(key) {
  try {
    return globalThis.localStorage?.getItem(key) === "true";
  } catch {
    return false;
  }
}

function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => (typeof window !== "undefined" && window.matchMedia ? window.matchMedia(query).matches : false));
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return undefined;
    const list = window.matchMedia(query);
    const onChange = () => setMatches(list.matches);
    onChange();
    list.addEventListener?.("change", onChange);
    return () => list.removeEventListener?.("change", onChange);
  }, [query]);
  return matches;
}

function isTyping(target) {
  const tag = target?.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || Boolean(target?.isContentEditable);
}

// Application frame. Two layout profiles (thehub-pr ADR 0020):
//   spatial-first  a map view (see map/views.js): the shared map fills the
//                  window and the status strip, navigation and the view's own
//                  panels float over it;
//   data-first     every other route: a padded, scrolling page.
// The map is created on the first map view and kept for the session.
export default function Layout() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [navCollapsed, setNavCollapsed] = useState(() => readFlag(NAV_COLLAPSED_KEY));
  const [immersiveOn, setImmersiveOn] = useState(false);
  const [navHiddenOn, setNavHidden] = useState(false);
  const { pathname } = useLocation();
  const view = mapViewForPath(pathname);
  const spatial = Boolean(view);
  const compact = useMediaQuery(COMPACT_QUERY);
  const immersive = spatial && immersiveOn;
  const navHidden = spatial && navHiddenOn;
  const immersiveToggleRef = useRef(null);
  const restoreRef = useRef(null);

  useEffect(() => {
    try {
      globalThis.localStorage?.setItem(NAV_COLLAPSED_KEY, String(navCollapsed));
    } catch {
      // Preference is not remembered; the control still works.
    }
  }, [navCollapsed]);

  const setImmersive = useCallback((next) => setImmersiveOn(Boolean(next)), []);

  // Focus follows the mode: onto the restore control when the chrome goes
  // away, back to the control that hid it when the chrome returns.
  const wasImmersive = useRef(false);
  useEffect(() => {
    if (immersive) restoreRef.current?.focus();
    else if (wasImmersive.current) immersiveToggleRef.current?.focus();
    wasImmersive.current = immersive;
  }, [immersive]);

  useEffect(() => {
    if (!spatial) return undefined;
    const onKey = (event) => {
      if (immersive && event.key === "Escape") {
        event.stopImmediatePropagation();
        event.preventDefault();
        setImmersiveOn(false);
        return;
      }
      // Alt+M: map only. Plain letters belong to the live map's own shortcuts.
      if (event.altKey && !event.ctrlKey && !event.metaKey && event.code === "KeyM" && !isTyping(event.target)) {
        event.preventDefault();
        setImmersiveOn((on) => !on);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [spatial, immersive]);

  const shell = useMemo(
    () => ({ spatial, compact, immersive, setImmersive, setNavHidden }),
    [spatial, compact, immersive, setImmersive],
  );

  return (
    <SharedMapProvider maplibregl={maplibregl}>
      <ShellContext.Provider value={shell}>
        <div className="shell text-foreground" data-profile={spatial ? "spatial" : "data"} data-immersive={immersive ? "true" : "false"} data-nav-hidden={navHidden ? "true" : "false"}>
          <SharedMapHost visible={spatial} />
          <PuertoRicoMapShell />
          <div className="shell-chrome flex h-screen flex-col" {...inertProps(immersive)}>
            {!navHidden && <TopStatusStrip />}
            <div className="shell-body flex flex-1 overflow-hidden">
              {/* Desktop sidebar */}
              <div className={navHidden ? "hidden" : "hidden md:flex md:flex-col"}>
                <div className="min-h-0 flex-1">
                  <Sidebar collapsed={spatial && navCollapsed} />
                </div>
                {spatial && (
                  <div className="shell-nav-actions" data-shell-part="nav-actions" style={{ maxWidth: navCollapsed ? "3.5rem" : "15rem" }}>
                    <button
                      type="button"
                      className="shell-action"
                      aria-pressed={navCollapsed}
                      aria-label={navCollapsed ? "Expand navigation" : "Collapse navigation"}
                      title={navCollapsed ? "Expand navigation" : "Collapse navigation"}
                      onClick={() => setNavCollapsed((value) => !value)}
                    >
                      {navCollapsed ? <PanelLeftOpen className="h-3.5 w-3.5" aria-hidden="true" /> : <PanelLeftClose className="h-3.5 w-3.5" aria-hidden="true" />}
                      {!navCollapsed && <span>Collapse</span>}
                    </button>
                    {!compact && (
                      <button
                        ref={immersiveToggleRef}
                        type="button"
                        className="shell-action"
                        aria-label="Map only"
                        title="Map only (Alt+M)"
                        onClick={() => setImmersiveOn(true)}
                      >
                        <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />
                        {!navCollapsed && <span>Map only</span>}
                      </button>
                    )}
                  </div>
                )}
              </div>

              {/* Mobile sidebar */}
              {mobileOpen && (
                <div className="fixed inset-0 md:hidden" style={{ zIndex: "var(--fd-layer-modal)", pointerEvents: "auto" }}>
                  <div className="absolute inset-0 bg-black/60" onClick={() => setMobileOpen(false)} />
                  <div className="absolute left-0 top-0 h-full">
                    <Sidebar onNavigate={() => setMobileOpen(false)} />
                  </div>
                </div>
              )}

              <div className="shell-column flex flex-1 flex-col overflow-hidden">
                <div data-shell-part="mobile-bar" className={navHidden ? "hidden" : "flex items-center gap-2 border-b border-border px-3 py-2 md:hidden"}>
                  <button
                    type="button"
                    onClick={() => setMobileOpen((v) => !v)}
                    aria-label={mobileOpen ? "Close navigation" : "Open navigation"}
                    aria-expanded={mobileOpen}
                    className="flex h-11 w-11 items-center justify-center rounded-lg border border-border bg-secondary text-foreground"
                  >
                    {mobileOpen ? <X className="h-4 w-4" aria-hidden="true" /> : <Menu className="h-4 w-4" aria-hidden="true" />}
                  </button>
                  <span className="text-sm font-semibold">Skywatcher-PR</span>
                  {spatial && compact && (
                    <button
                      ref={immersiveToggleRef}
                      type="button"
                      onClick={() => setImmersiveOn(true)}
                      aria-label="Map only"
                      className="ml-auto flex h-11 w-11 items-center justify-center rounded-lg border border-border bg-secondary text-foreground"
                    >
                      <Maximize2 className="h-4 w-4" aria-hidden="true" />
                    </button>
                  )}
                </div>
                {spatial ? (
                  <main className="shell-main relative flex-1 overflow-hidden">
                    <Outlet />
                  </main>
                ) : (
                  <main {...scrollRegion()} className="flex-1 overflow-y-auto scrollbar-thin">
                    <div className="mx-auto max-w-[1400px] space-y-5 p-4 md:p-6">
                      <Outlet />
                    </div>
                  </main>
                )}
              </div>
            </div>
          </div>
          {immersive && (
            <button ref={restoreRef} type="button" className="shell-restore" onClick={() => setImmersiveOn(false)}>
              <Eye className="h-4 w-4" aria-hidden="true" />
              Show controls
            </button>
          )}
        </div>
      </ShellContext.Provider>
    </SharedMapProvider>
  );
}
