import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { maplibregl } from "@/map/maplibre";
import "maplibre-gl/dist/maplibre-gl.css";
import { Eye, Maximize2, PanelLeft } from "lucide-react";
import Sidebar from "./Sidebar";
import TopStatusStrip from "./TopStatusStrip";
import PuertoRicoMapShell from "./PuertoRicoMapShell";
import { useGlassSidebar } from "@/hooks/useGlassSidebar";
import { scrollRegion } from "@/lib/scrollRegion";
import { SharedMapHost, SharedMapProvider, inertProps } from "@/map/SharedMap";
import { mapViewForPath } from "@/map/views";
import { ShellContext } from "@/components/overlay/ShellContext";

const SIDEBAR_ID = "app-sidebar";
const COMPACT_QUERY = "(max-width: 767px)";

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
  const sidebar = useGlassSidebar();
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

  // The floating panel pushes the page over while it is open on a wide screen.
  const paddingLeft = sidebar.open && !sidebar.mobile && !navHidden ? "calc(18rem + 0.75rem)" : 0;
  // Behind the full-screen mobile overlay nothing may take focus. React 18 wants "" or undefined, not a boolean.
  const covered = sidebar.mobile && sidebar.open ? "" : undefined;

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
            {!navHidden && <div inert={covered}><TopStatusStrip /></div>}
            <div className="shell-body relative flex flex-1 overflow-hidden">
              {!navHidden && <Sidebar sidebar={sidebar} id={SIDEBAR_ID} />}

              <div
                inert={covered}
                className="shell-column flex flex-1 flex-col overflow-hidden transition-[padding] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:transition-none"
                style={{ paddingLeft, transitionDuration: sidebar.instant ? "0ms" : undefined }}
              >
                <div data-shell-part="mobile-bar" className={navHidden ? "hidden" : "flex items-center gap-2 border-b border-border px-3 py-2"}>
                  <button
                    type="button"
                    ref={sidebar.toggleRef}
                    onClick={sidebar.toggle}
                    aria-label={sidebar.open ? "Close navigation" : "Open navigation"}
                    aria-expanded={sidebar.open}
                    aria-controls={SIDEBAR_ID}
                    aria-keyshortcuts="Control+Backslash Meta+Backslash"
                    className="flex h-11 w-11 items-center justify-center rounded-lg border border-border bg-secondary text-foreground"
                  >
                    <PanelLeft className="h-4 w-4" aria-hidden="true" />
                  </button>
                  <span className="text-sm font-semibold">Skywatcher-PR</span>
                  {spatial && (
                    <button
                      ref={immersiveToggleRef}
                      type="button"
                      onClick={() => setImmersiveOn(true)}
                      aria-label="Map only"
                      title="Map only (Alt+M)"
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
