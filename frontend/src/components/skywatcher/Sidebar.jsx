import React from "react";
import { Link, useLocation } from "react-router-dom";
import {
  LayoutDashboard, Map, Plane, IdCard, Camera, Route as RouteIcon,
  Building2, TowerControl, ClipboardCheck, Share2, GaugeCircle,
  Crosshair, ScanSearch, ScanEye, ScanLine, Archive, Satellite, Telescope, Video, Radar, Footprints,
} from "lucide-react";
import { PROGRAM } from "@/lib/skywatcher";
import brandMark from "@/assets/icon-64.png?inline";

const NAV = [
  { to: "/space-track", label: "Space-Track Control", icon: Satellite },
  { to: "/space-track/sky", label: "Sky Target Finder", icon: Telescope },
  { to: "/sky-cameras", label: "Sky Cameras", icon: Video },
  { to: "/", label: "Command Dashboard", icon: LayoutDashboard },
  { to: "/console", label: "Interactive Console", icon: Map },
  { to: "/live", label: "Live Airspace", icon: Radar },
  { to: "/observations", label: "Airspace Observations", icon: Plane },
  { to: "/aircraft", label: "Aircraft Profiles", icon: IdCard },
  { to: "/fr24", label: "FR24 Intake", icon: Camera },
  { to: "/flight-archive", label: "Flight Archive", icon: Archive },
  { to: "/spatial-truth", label: "Aircraft Spatial Truth", icon: Crosshair },
  { to: "/routes", label: "Route-Line Mining", icon: RouteIcon },
  { to: "/infrastructure", label: "Infrastructure Links", icon: Building2 },
  { to: "/airports", label: "PR Airports", icon: TowerControl },
  { to: "/review", label: "Manual Review", icon: ClipboardCheck },
  { to: "/export", label: "Federation Export", icon: Share2 },
  { to: "/readiness", label: "Readiness / Blockers", icon: GaugeCircle },
  { to: "/calibration", label: "SATIM Calibration", icon: ScanSearch },
  { to: "/satim/dirt-paths", label: "Dirt-Path Tracer", icon: Footprints },
  { to: "/satim/scene-sweep", label: "Scene Sweep", icon: ScanLine },
  { to: "/analysis", label: "Analysis Lenses", icon: ScanEye },
];

// An entry is active when the path is the entry itself or lies below it on a segment
// boundary; the longest such entry wins, so /space-track/sky highlights only its own
// entry and not Space-Track Control.
function matchesPath(to, pathname) {
  if (to === "/") return pathname === "/";
  return pathname === to || pathname.startsWith(`${to}/`);
}

// `collapsed` shrinks the sidebar to an icon rail (map views only); every
// entry keeps its accessible name.
export default function Sidebar({ onNavigate, collapsed = false }) {
  const { pathname } = useLocation();
  const activeTo = NAV.reduce(
    (best, item) => (matchesPath(item.to, pathname) && item.to.length > (best?.length ?? 0) ? item.to : best),
    null,
  );
  return (
    <aside data-shell-part="nav" data-collapsed={collapsed ? "true" : "false"} className={`flex h-full shrink-0 flex-col border-r border-border bg-[hsl(220_34%_6%)] ${collapsed ? "w-14" : "w-60"}`}>
      <div className={`flex items-center gap-2.5 border-b border-border py-4 ${collapsed ? "justify-center px-2" : "px-4"}`}>
        <img src={brandMark} alt="" aria-hidden="true" className="h-9 w-9 rounded-lg" />
        <div className={collapsed ? "sr-only" : "min-w-0"}>
          <p className="truncate text-sm font-bold tracking-tight text-foreground">{PROGRAM.appName}</p>
          <p className="truncate font-mono text-[10px] text-muted-foreground">{PROGRAM.federationRole}</p>
        </div>
      </div>

      <nav className="flex-1 space-y-0.5 overflow-y-auto p-2 scrollbar-thin">
        {NAV.map((item) => {
          const active = item.to === activeTo;
          const Icon = item.icon;
          return (
            <Link
              key={item.to}
              to={item.to}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              title={collapsed ? item.label : undefined}
              className={`flex items-center gap-3 rounded-lg py-2 text-sm font-medium transition ${collapsed ? "justify-center px-0" : "px-3"} ${
                active
                  ? "bg-primary/12 text-primary ring-1 ring-primary/25"
                  : "text-muted-foreground hover:bg-secondary hover:text-foreground"
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className={collapsed ? "sr-only" : "truncate"}>{item.label}</span>
            </Link>
          );
        })}
      </nav>

      <div className={collapsed ? "sr-only" : "border-t border-border px-3 py-3"}>
        <div className="rounded-lg border border-[hsl(38_100%_50%/0.25)] bg-[hsl(38_100%_50%/0.06)] px-2.5 py-2">
          <p className="text-[9px] font-bold uppercase tracking-wider text-[hsl(38_100%_64%)]">Production Status</p>
          <p className="mt-0.5 font-mono text-[10px] font-semibold text-[hsl(38_100%_64%)]">
            {PROGRAM.productionStatus}
          </p>
        </div>
      </div>
    </aside>
  );
}
