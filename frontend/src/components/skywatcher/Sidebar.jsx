import React, { useEffect, useId, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import {
  Anchor, LayoutDashboard, Map, Plane, IdCard, Camera, Route as RouteIcon,
  Building2, TowerControl, ClipboardCheck, Share2, GaugeCircle,
  Crosshair, ScanSearch, ScanEye, ScanLine, Archive, Satellite, Telescope, Video, Radar, Settings, X, Footprints,
} from "lucide-react";
import { PROGRAM } from "@/lib/skywatcher";
import { SIDEBAR_OPACITY } from "@/hooks/useGlassSidebar";
import brandMark from "@/assets/icon-64.png?inline";

const NAV_GROUPS = [
  {
    id: "sky",
    label: "Sky",
    items: [
      { to: "/space-track", label: "Space-Track Control", icon: Satellite },
      { to: "/space-track/sky", label: "Sky Target Finder", icon: Telescope },
      { to: "/sky-cameras", label: "Sky Cameras", icon: Video },
    ],
  },
  {
    id: "airspace",
    label: "Airspace",
    items: [
      { to: "/", label: "Command Dashboard", icon: LayoutDashboard },
      { to: "/console", label: "Interactive Console", icon: Map },
      { to: "/live", label: "Live Airspace", icon: Radar },
      { to: "/observations", label: "Airspace Observations", icon: Plane },
      { to: "/aircraft", label: "Aircraft Profiles", icon: IdCard },
      { to: "/fr24", label: "FR24 Intake", icon: Camera },
      { to: "/flight-archive", label: "Flight Archive", icon: Archive },
      { to: "/spatial-truth", label: "Aircraft Spatial Truth", icon: Crosshair },
      { to: "/routes", label: "Route-Line Mining", icon: RouteIcon },
    ],
  },
  {
    id: "ocean",
    label: "Ocean",
    items: [
      { to: "/ocean", label: "OceanWatcher", icon: Anchor },
    ],
  },
  {
    id: "operations",
    label: "Infrastructure & review",
    items: [
      { to: "/infrastructure", label: "Infrastructure Links", icon: Building2 },
      { to: "/airports", label: "PR Airports", icon: TowerControl },
      { to: "/review", label: "Manual Review", icon: ClipboardCheck },
      { to: "/export", label: "Federation Export", icon: Share2 },
      { to: "/readiness", label: "Readiness / Blockers", icon: GaugeCircle },
      { to: "/calibration", label: "SATIM Calibration", icon: ScanSearch },
      { to: "/satim/dirt-paths", label: "Dirt-Path Tracer", icon: Footprints },
      { to: "/satim/scene-sweep", label: "Scene Sweep", icon: ScanLine },
      { to: "/analysis", label: "Analysis Lenses", icon: ScanEye },
    ],
  },
];
const NAV = NAV_GROUPS.flatMap((group) => group.items);
// The first three entries are drawn large, like the reference sidebar.
const PRIMARY_COUNT = 3;

// An entry is active when the path is the entry itself or lies below it on a segment
// boundary; the longest such entry wins, so /space-track/sky highlights only its own
// entry and not Space-Track Control.
function matchesPath(to, pathname) {
  if (to === "/") return pathname === "/";
  return pathname === to || pathname.startsWith(`${to}/`);
}

// The settings pill: a small popover with the sidebar opacity slider.
function SettingsPill({ sidebar }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const rootRef = useRef(null);
  const buttonRef = useRef(null);
  const percent = Math.round(sidebar.opacity * 100);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      setOpen(false);
      buttonRef.current?.focus();
    };
    const onPointer = (event) => { if (!rootRef.current?.contains(event.target)) setOpen(false); };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  return (
    <div className="relative" ref={rootRef}>
      {open && (
        <div
          id={panelId}
          role="group"
          aria-label="Sidebar settings"
          className="absolute bottom-[calc(100%+0.6rem)] right-0 grid w-64 gap-2 rounded-2xl border border-border bg-popover/95 p-4 text-sm text-foreground shadow-2xl backdrop-blur-xl"
        >
          <div className="flex items-baseline justify-between">
            <label htmlFor={`${panelId}-opacity`} className="font-semibold">Sidebar opacity</label>
            <output htmlFor={`${panelId}-opacity`} className="tabular-nums text-muted-foreground">{percent}%</output>
          </div>
          <input
            id={`${panelId}-opacity`}
            type="range"
            min={SIDEBAR_OPACITY.min * 100}
            max={SIDEBAR_OPACITY.max * 100}
            step={1}
            value={percent}
            aria-valuetext={`${percent}%`}
            onChange={(event) => sidebar.setOpacity(Number(event.target.value) / 100)}
            className="h-11 w-full accent-primary"
          />
          <button
            type="button"
            onClick={sidebar.resetOpacity}
            className="min-h-11 justify-self-start rounded-full border border-border px-4 hover:bg-secondary"
          >
            Reset
          </button>
        </div>
      )}
      <div className="glass-pill">
        <button
          type="button"
          ref={buttonRef}
          aria-label="Sidebar settings"
          aria-expanded={open}
          aria-controls={open ? panelId : undefined}
          onClick={() => setOpen((value) => !value)}
        >
          <Settings className="h-5 w-5" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}

export default function Sidebar({ sidebar, id }) {
  const { pathname } = useLocation();
  const activeTo = NAV.reduce(
    (best, item) => (matchesPath(item.to, pathname) && item.to.length > (best?.length ?? 0) ? item.to : best),
    null,
  );
  const navigate = sidebar.closeOnMobile;
  let index = 0;
  return (
    <aside
      id={id}
      className="glass-sidebar"
      aria-label="Navigation"
      aria-hidden={sidebar.open ? undefined : true}
      inert={sidebar.open ? undefined : ""}
      data-open={sidebar.open ? "true" : "false"}
      data-instant={sidebar.instant ? "true" : undefined}
      style={{ "--fd-sidebar-opacity": sidebar.opacity }}
      {...sidebar.swipe}
    >
      <div className="flex shrink-0 items-center gap-2.5 px-4 py-4">
        <img src={brandMark} alt="" aria-hidden="true" className="h-9 w-9 rounded-lg" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-bold tracking-tight text-foreground">{PROGRAM.appName}</p>
          <p className="truncate font-mono text-[10px] text-muted-foreground">{PROGRAM.federationRole}</p>
        </div>
        {sidebar.mobile && (
          <button
            type="button"
            ref={sidebar.closeRef}
            onClick={() => sidebar.setOpen(false)}
            aria-label="Close navigation"
            aria-controls={id}
            className="flex h-11 w-11 items-center justify-center rounded-full hover:bg-secondary"
          >
            <X className="h-6 w-6" aria-hidden="true" />
          </button>
        )}
      </div>

      <div className="glass-sidebar__scroll scrollbar-thin">
        <nav aria-label="Primary" className="space-y-3 px-2 py-1">
          {NAV_GROUPS.map((group) => (
            <section key={group.id}>
              <h2 className="px-3 pb-1 pt-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">{group.label}</h2>
              <ul>
                {group.items.map((item) => {
                  const active = item.to === activeTo;
                  const Icon = item.icon;
                  const position = index++;
                  const primary = position < PRIMARY_COUNT;
                  return (
                    <li key={item.to} className="glass-row py-0.5" style={{ "--row-index": position }}>
                      <Link
                        to={item.to}
                        onClick={navigate}
                        aria-current={active ? "page" : undefined}
                        className={`flex min-h-11 items-center gap-3 rounded-xl px-3 py-2 font-semibold transition ${primary ? "text-xl" : "text-sm"} ${
                          active
                            ? "bg-primary/15 text-primary ring-1 ring-primary/25"
                            : "text-foreground/85 hover:bg-secondary hover:text-foreground"
                        }`}
                      >
                        <Icon className={`shrink-0 ${primary ? "h-6 w-6" : "h-4 w-4"}`} aria-hidden="true" />
                        <span className="truncate">{item.label}</span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </nav>

        <div className="mx-3 mt-4 rounded-lg border border-[hsl(38_100%_50%/0.25)] bg-[hsl(38_100%_50%/0.06)] px-2.5 py-2">
          <p className="text-[9px] font-bold uppercase tracking-wider text-[hsl(38_100%_64%)]">Production Status</p>
          <p className="mt-0.5 font-mono text-[10px] font-semibold text-[hsl(38_100%_64%)]">
            {PROGRAM.productionStatus}
          </p>
        </div>
      </div>

      <div className="glass-sidebar__dock">
        <SettingsPill sidebar={sidebar} />
      </div>
    </aside>
  );
}
