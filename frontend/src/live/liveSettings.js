// Persisted, per-browser preferences for the /live map (non-evidentiary UI
// state, stored in localStorage like the console viewport).
import { DEFAULT_BASE_LAYER, OVERLAYS, findBaseLayer, validateCustomTemplate } from "./sourceCatalog.js";
import { UNIT_SYSTEMS } from "./aircraftModel.js";
import { NO_FILTERS, normalizeFilters } from "./filters.js";

export const SETTINGS_STORAGE_KEY = "skywatcher.live.settings.v1";

export const PUERTO_RICO_HOME = Object.freeze({ center: [-66.45, 18.22], zoom: 7.4 });

// Every part laid over the map, in the order the Panels menu lists them.
export const PANELS = Object.freeze([
  { id: "strip", label: "Status strip", open: true },
  { id: "list", label: "Aircraft list", open: false },
  { id: "card", label: "Selected aircraft", open: true },
  { id: "filters", label: "Filters", open: false },
  { id: "timeline", label: "Timeline", open: false },
  { id: "layers", label: "Map layers", open: false },
  { id: "sources", label: "Data sources", open: false },
  { id: "cursor", label: "Cursor position", open: true },
  { id: "tools", label: "Letter buttons", open: true },
  { id: "settings", label: "Settings", open: false },
]);
const DEFAULT_PANELS = Object.freeze(Object.fromEntries(PANELS.map((panel) => [panel.id, panel.open])));
// The panels that would cover a phone's map: opening one closes the others.
export const SHEETS = Object.freeze(["list", "card", "filters", "timeline", "layers", "sources", "settings"]);

export function togglePanel(panels, id, { compact = false, open = !panels[id] } = {}) {
  const next = { ...panels, [id]: open };
  if (compact && open && SHEETS.includes(id)) for (const other of SHEETS) if (other !== id) next[other] = false;
  return next;
}

export const DEFAULT_SETTINGS = Object.freeze({
  baseLayer: DEFAULT_BASE_LAYER,
  overlays: [],
  features: { aircraftWebGL: true, aircraftPositions: true, aircraftTrails: true, yourPosition: true, rangeRings: true },
  units: "nautical",
  mapDim: true,
  mapDimAmount: 0.45,
  rangeRings: [100, 150, 200],
  home: PUERTO_RICO_HOME,
  refreshS: 5,
  labels: false,
  extendedLabels: false,
  trackLabels: false,
  ageLabels: false,
  mode3d: false,
  exaggeration: 3,
  panels: DEFAULT_PANELS,
  filters: NO_FILTERS,
  customTemplate: "",
  timeZone: "",
});

const clampNumber = (value, min, max, fallback) => {
  const n = Number(value);
  return Number.isFinite(n) ? Math.min(max, Math.max(min, n)) : fallback;
};

export function normalizeSettings(value = {}) {
  const overlayIds = new Set(OVERLAYS.map((entry) => entry.id));
  const customTemplate = typeof value.customTemplate === "string" && !validateCustomTemplate(value.customTemplate)
    ? value.customTemplate.trim()
    : "";
  let baseLayer = typeof value.baseLayer === "string" ? value.baseLayer : DEFAULT_SETTINGS.baseLayer;
  if (baseLayer === "custom_tiles" ? !customTemplate : !findBaseLayer(baseLayer)) baseLayer = DEFAULT_SETTINGS.baseLayer;
  const home = value.home && Array.isArray(value.home.center) ? {
    center: [clampNumber(value.home.center[0], -180, 180, PUERTO_RICO_HOME.center[0]), clampNumber(value.home.center[1], -85, 85, PUERTO_RICO_HOME.center[1])],
    zoom: clampNumber(value.home.zoom, 1, 18, PUERTO_RICO_HOME.zoom),
  } : { ...PUERTO_RICO_HOME, center: [...PUERTO_RICO_HOME.center] };
  const rings = Array.isArray(value.rangeRings)
    ? value.rangeRings.map(Number).filter((n) => Number.isFinite(n) && n > 0 && n <= 2000).slice(0, 8)
    : [...DEFAULT_SETTINGS.rangeRings];
  return {
    baseLayer,
    overlays: Array.isArray(value.overlays) ? [...new Set(value.overlays.filter((id) => overlayIds.has(id)))] : [],
    features: { ...DEFAULT_SETTINGS.features, ...Object.fromEntries(Object.entries(value.features || {}).map(([k, v]) => [k, Boolean(v)])) },
    units: UNIT_SYSTEMS[value.units] ? value.units : DEFAULT_SETTINGS.units,
    mapDim: value.mapDim === undefined ? DEFAULT_SETTINGS.mapDim : Boolean(value.mapDim),
    mapDimAmount: clampNumber(value.mapDimAmount, 0, 0.9, DEFAULT_SETTINGS.mapDimAmount),
    rangeRings: rings,
    home,
    refreshS: clampNumber(value.refreshS, 2, 60, DEFAULT_SETTINGS.refreshS),
    labels: Boolean(value.labels),
    extendedLabels: Boolean(value.extendedLabels),
    trackLabels: Boolean(value.trackLabels),
    ageLabels: Boolean(value.ageLabels),
    mode3d: Boolean(value.mode3d),
    exaggeration: clampNumber(value.exaggeration, 1, 10, DEFAULT_SETTINGS.exaggeration),
    panels: Object.fromEntries(PANELS.map(({ id, open }) => [id, typeof value.panels?.[id] === "boolean" ? value.panels[id] : open])),
    filters: normalizeFilters(value.filters || {}),
    customTemplate,
    timeZone: typeof value.timeZone === "string" ? value.timeZone : "",
  };
}

export function loadSettings(storage = globalThis?.localStorage) {
  try {
    const raw = storage?.getItem(SETTINGS_STORAGE_KEY);
    return normalizeSettings(raw ? JSON.parse(raw) : {});
  } catch {
    return normalizeSettings({});
  }
}

export function saveSettings(settings, storage = globalThis?.localStorage) {
  const normalized = normalizeSettings(settings);
  try {
    storage?.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(normalized));
  } catch {
    // Private mode / blocked storage: settings stay in memory for this visit.
  }
  return normalized;
}

export function browserTimeZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}
