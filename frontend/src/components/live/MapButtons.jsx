import React from "react";
import {
  ChevronLeft, ChevronRight, Database, Expand, Filter, History, Layers, LayoutPanelLeft, Minus, Navigation2, Plus, Settings, Shrink,
} from "lucide-react";
import { QUICK_BASEMAPS } from "@/live/sourceCatalog";
import { useSignal } from "@/live/signal";

// Letter buttons with the same keys and meanings as the adsb.lol map.
export const TOP_BUTTONS = Object.freeze([
  { id: "U", title: "(U) Only show military aircraft" },
  { id: "H", title: "(H)ome / reset map" },
  { id: "T", title: "All (T)racks" },
]);

export const SIDE_BUTTONS = Object.freeze([
  { id: "L", title: "Toggle (L)abels" },
  { id: "O", title: "Toggle label extensi(O)ns" },
  { id: "K", title: "Toggle trac(K) labels" },
  { spacer: true },
  { id: "M", title: "Toggle (M)ulti-select" },
  { spacer: true },
  { id: "P", title: "(P)ersistence mode" },
  { id: "I", title: "(I)solate: only show selected aircraft" },
  { spacer: true },
  { id: "R", title: "Follow a (R)andom aircraft" },
  { id: "F", title: "(F)ollow selected aircraft" },
]);

const base = "flex h-9 w-9 shrink-0 items-center justify-center rounded-md border text-sm font-bold shadow-md transition select-none";
const tone = (active) => (active
  ? "border-white/70 bg-white/85 text-slate-900"
  : "border-white/15 bg-slate-700/75 text-slate-100 hover:bg-slate-600/85");

/**
 * @param {object} props
 * @param {string} [props.label] - text shown when the button has no icon child.
 * @param {string} props.title
 * @param {boolean} [props.active]
 * @param {() => void} props.onClick
 * @param {React.ReactNode} [props.children]
 * @param {string} [props.className]
 */
export function MapButton({ label, title, active = false, onClick, children, className = "" }) {
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      aria-pressed={active}
      onClick={onClick}
      className={`${base} ${tone(active)} ${className}`}
    >
      {children || <span className="font-mono">{label}</span>}
    </button>
  );
}

/** Points north; click to turn the map back. */
export function Compass({ camera, onNorth }) {
  const { bearing, pitch } = useSignal(camera);
  const title = `(N)orth up: map turned ${Math.round((bearing + 360) % 360)}°, tilted ${Math.round(pitch)}°`;
  return (
    <MapButton title={title} active={Math.abs(bearing) > 0.5 || pitch > 0.5} onClick={onNorth}>
      <Navigation2 className="h-4 w-4 fill-current" style={{ transform: `rotate(${-bearing}deg)` }} aria-hidden="true" />
    </MapButton>
  );
}

export function TopButtons({ active, onPress, panels, onPanel, filterCount = 0, menuOpen, onMenu, mode3d, on3d, camera, onNorth }) {
  const panel = (id, title, icon) => (
    <MapButton title={title} active={Boolean(panels[id])} onClick={() => onPanel(id)}>{icon}</MapButton>
  );
  return (
    <div role="group" aria-label="Map controls" className="pointer-events-auto flex flex-wrap items-center justify-end gap-2">
      {TOP_BUTTONS.map((button) => (
        <MapButton key={button.id} label={button.id} title={button.title} active={Boolean(active[button.id])} onClick={() => onPress(button.id)} />
      ))}
      {panel("timeline", "Timeline and pla(Y)back", <History className="h-4 w-4" />)}
      <MapButton title={filterCount ? `Filters: ${filterCount} on` : "Filters"} active={Boolean(panels.filters)} onClick={() => onPanel("filters")} className="relative">
        <Filter className="h-4 w-4" />
        {filterCount > 0 && <span aria-hidden="true" className="absolute -right-1.5 -top-1.5 rounded-full bg-amber-300 px-1 text-[10px] leading-4 text-slate-900">{filterCount}</span>}
      </MapButton>
      {panel("layers", "Map layers", <Layers className="h-4 w-4" />)}
      {panel("sources", "Data sources and recorder", <Database className="h-4 w-4" />)}
      <MapButton title="Show or hide panels" active={menuOpen} onClick={onMenu}><LayoutPanelLeft className="h-4 w-4" /></MapButton>
      <MapButton label={mode3d ? "2D" : "3D"} title={mode3d ? "Switch to 2(D)" : "Switch to 3(D): terrain and flight heights"} active={mode3d} onClick={on3d} />
      <Compass camera={camera} onNorth={onNorth} />
    </div>
  );
}

export function BasemapSwitch({ baseLayer, onChange }) {
  return (
    <div role="group" aria-label="Map background" className="pointer-events-auto flex w-max overflow-hidden rounded-md border border-white/15 text-[11px] shadow-md">
      {QUICK_BASEMAPS.map((entry) => (
        <button
          key={entry.id} type="button" title={entry.hint} aria-pressed={baseLayer === entry.id} onClick={() => onChange(entry.id)}
          className={`px-2 py-1 ${baseLayer === entry.id ? "bg-white/85 font-semibold text-slate-900" : "bg-slate-800/85 text-slate-100 hover:bg-slate-600/85"}`}
        >
          {entry.label}
        </button>
      ))}
    </div>
  );
}

export function SideButtons({ active, onPress, sidebarOpen, onSidebar, fullscreen, onFullscreen, settingsOpen, onSettings, onZoom, showLetters = true }) {
  return (
    // One column, so the zoom buttons can never overlap the letter buttons on
    // short screens (e.g. a phone with the replay bar open).
    <div className="pointer-events-none absolute bottom-[calc(var(--live-credits,0px)+0.5rem)] right-2 top-2 z-20 flex flex-col items-center gap-1.5">
      <div className="pointer-events-auto flex min-h-0 flex-col items-center gap-1.5 overflow-y-auto [scrollbar-width:none]">
        <MapButton title={sidebarOpen ? "Collapse aircraft sidebar" : "Expand aircraft sidebar"} active={sidebarOpen} onClick={onSidebar}>
          {sidebarOpen ? <ChevronRight className="h-5 w-5" /> : <ChevronLeft className="h-5 w-5" />}
        </MapButton>
        <MapButton title={fullscreen ? "Exit fullscreen" : "Fullscreen"} active={fullscreen} onClick={onFullscreen}>
          {fullscreen ? <Shrink className="h-4 w-4" /> : <Expand className="h-4 w-4" />}
        </MapButton>
        <MapButton title="Settings" active={settingsOpen} onClick={onSettings}>
          <Settings className="h-4 w-4" />
        </MapButton>
        {showLetters && SIDE_BUTTONS.map((button, index) => (button.spacer
          ? <div key={`spacer-${index}`} className="h-1.5 shrink-0" aria-hidden="true" />
          : <MapButton key={button.id} label={button.id} title={button.title} active={Boolean(active[button.id])} onClick={() => onPress(button.id)} />
        ))}
      </div>
      <div className="pointer-events-auto mt-auto flex flex-col gap-1.5 pt-1.5">
        <button type="button" aria-label="Zoom in" title="Zoom in" onClick={() => onZoom(1)} className="flex h-9 w-9 items-center justify-center rounded-full border border-white/20 bg-indigo-900/80 text-white shadow-md hover:bg-indigo-800">
          <Plus className="h-5 w-5" />
        </button>
        <button type="button" aria-label="Zoom out" title="Zoom out" onClick={() => onZoom(-1)} className="flex h-9 w-9 items-center justify-center rounded-full border border-white/20 bg-indigo-900/80 text-white shadow-md hover:bg-indigo-800">
          <Minus className="h-5 w-5" />
        </button>
      </div>
    </div>
  );
}
