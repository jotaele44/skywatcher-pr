import React from "react";
import { Outlet, useLocation } from "react-router-dom";
import { PanelLeft } from "lucide-react";
import Sidebar from "./Sidebar";
import TopStatusStrip from "./TopStatusStrip";
import { useGlassSidebar } from "@/hooks/useGlassSidebar";
import { scrollRegion } from "@/lib/scrollRegion";

// Routes that render an edge-to-edge map instead of a padded page.
const FULL_BLEED_ROUTES = new Set(["/live"]);
const SIDEBAR_ID = "app-sidebar";

export default function Layout() {
  const sidebar = useGlassSidebar();
  const { pathname } = useLocation();
  const fullBleed = FULL_BLEED_ROUTES.has(pathname);
  // The floating panel pushes the page over while it is open on a wide screen.
  const paddingLeft = sidebar.open && !sidebar.mobile ? "calc(18rem + 0.75rem)" : 0;
  // Behind the full-screen mobile overlay nothing may take focus. React 18 wants "" or undefined, not a boolean.
  const covered = sidebar.mobile && sidebar.open ? "" : undefined;
  return (
    <div className="flex h-screen flex-col bg-background text-foreground">
      <div inert={covered}><TopStatusStrip /></div>
      <div className="relative flex flex-1 overflow-hidden">
        <Sidebar sidebar={sidebar} id={SIDEBAR_ID} />

        <div
          inert={covered}
          className="flex flex-1 flex-col overflow-hidden transition-[padding] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:transition-none"
          style={{ paddingLeft, transitionDuration: sidebar.instant ? "0ms" : undefined }}
        >
          <div className="flex items-center gap-2 border-b border-border px-3 py-2">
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
          </div>
          {fullBleed ? (
            <main className="relative flex-1 overflow-hidden">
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
  );
}
