// One MapLibre map for the whole application (ADR-0004, hub ADR 0020).
//
// The store owns the map instance and its basemap. A page "activates" a view
// (see map/views.js); the store switches the basemap when the view needs a
// different one and reports `ready` once that style has loaded. Layer
// controllers (evidence layers, the live engine, the console runtime) attach
// to the map while their view is ready and remove what they added when it is
// not. The map itself is created once and never destroyed on navigation.
import { plainStyleOnFailure } from "./styleFallback";
import { assertOfflineStyle } from "../console/basemapRegistry.js";
import { FEDERATION_NO_INSETS, federationInsetOffset } from "@pr-federation/react";
import { exposeMap } from "./testHandle.js";

/** @type {Readonly<{top: number, right: number, bottom: number, left: number}>} */
export const NO_INSETS = FEDERATION_NO_INSETS;

// Screen offset that keeps a camera target centred in the area the overlays
// leave free. MapLibre applies `offset` per camera move, so the map container
// is never resized and the camera never moves when a panel opens or closes.
// The arithmetic is the shared helper's; this returns null for "no offset" so
// callers can leave the option off a camera move.
export function insetOffset(insets = NO_INSETS) {
  const [x, y] = federationInsetOffset({ ...NO_INSETS, ...insets });
  return x === 0 && y === 0 ? null : [x, y];
}

function sameInsets(a, b) {
  return a.top === b.top && a.right === b.right && a.bottom === b.bottom && a.left === b.left;
}

function sameRows(a, b) {
  if (a === b) return true;
  if (!a || !b || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) if (a[i] !== b[i]) return false;
  return true;
}

const EMPTY_ROWS = Object.freeze([]);
/** @type {Readonly<{observations: readonly any[], airports: readonly any[], assets: readonly any[], routes: readonly any[], diagnostic: boolean}>} */
const EMPTY_EVIDENCE = Object.freeze({ observations: EMPTY_ROWS, airports: EMPTY_ROWS, assets: EMPTY_ROWS, routes: EMPTY_ROWS, diagnostic: true });

export class SharedMapStore {
  constructor({ maplibregl = null } = {}) {
    this.maplibregl = maplibregl;
    this.container = null;
    this.map = null;
    this.view = null;
    this.styleKey = null;
    this.offline = false;
    this.ready = false;
    this.epoch = 0;
    this.error = null;
    this.insets = NO_INSETS;
    this.evidence = EMPTY_EVIDENCE;
    this.slots = { toggles: null, panels: null };
    this.overlay = null;
    this.pending = null;
    this.styleToken = 0;
    this.listeners = new Set();
    this.snapshot = this.buildSnapshot();
  }

  // ── subscription (useSyncExternalStore) ────────────────────────────────────
  subscribe = (listener) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  getSnapshot = () => this.snapshot;

  buildSnapshot() {
    return {
      map: this.map,
      view: this.view,
      styleKey: this.styleKey,
      ready: this.ready,
      epoch: this.epoch,
      error: this.error,
      styleError: this.styleError ?? null,
      insets: this.insets,
      evidence: this.evidence,
      slots: this.slots,
      overlay: this.overlay,
    };
  }

  emit() {
    this.snapshot = this.buildSnapshot();
    for (const listener of [...this.listeners]) listener();
  }

  // ── host element ───────────────────────────────────────────────────────────
  setContainer(node) {
    if (node === this.container) return;
    this.container = node;
    if (node && this.pending && !this.map) {
      const pending = this.pending;
      this.pending = null;
      this.activate(pending.view, pending.options);
    }
  }

  // ── views ──────────────────────────────────────────────────────────────────
  /**
   * @param {string} view - id from map/views.js
   * @param {object} options
   * @param {string} options.styleKey - identity of the basemap; the style is only replaced when it changes.
   * @param {any} options.style - MapLibre style object or URL.
   * @param {{center: number[], zoom: number, bearing?: number, pitch?: number}} [options.camera] - used only when the map is first created.
   * @param {boolean} [options.offline] - the style must not reference any network resource.
   */
  activate(view, options) {
    const { styleKey, style, camera, offline = false } = options;
    this.view = view;
    this.offline = offline;
    if (offline) assertOfflineStyle(style);
    if (!this.map) {
      if (!this.container) {
        this.pending = { view, options };
        this.emit();
        return;
      }
      if (!this.maplibregl?.Map) {
        this.error = new Error("MapLibre GL JS is unavailable.");
        this.emit();
        return;
      }
      try {
        this.map = new this.maplibregl.Map({
          container: this.container,
          style,
          center: camera?.center ?? [-66.35, 18.2],
          zoom: camera?.zoom ?? 8.2,
          bearing: camera?.bearing ?? 0,
          pitch: camera?.pitch ?? 0,
          attributionControl: false,
          maxPitch: 85,
        });
      } catch (error) {
        // No WebGL. Views keep working without a map and say so.
        this.error = error instanceof Error ? error : new Error(String(error));
        this.emit();
        return;
      }
      this.error = null;
      exposeMap("shared", this.map);
      this.styleKey = styleKey;
      this.awaitStyle(style);
    } else if (styleKey !== this.styleKey) {
      this.styleKey = styleKey;
      this.map.setStyle(style, { diff: false });
      this.awaitStyle(style);
    }
    this.emit();
  }

  awaitStyle(style) {
    this.ready = false;
    this.styleToken += 1;
    this.styleError = null;
    this.stopStyleFallback?.();
    this.stopStyleFallback = typeof style === "string"
      ? plainStyleOnFailure(this.map, (message) => {
        this.styleError = message;
        this.styleKey = "unavailable"; // so the next view change tries again
      })
      : null;
    const token = this.styleToken;
    this.map.once("style.load", () => {
      if (token !== this.styleToken) return;
      if (this.offline) {
        try {
          assertOfflineStyle(this.map.getStyle());
        } catch (error) {
          this.error = error;
          this.emit();
          return;
        }
      }
      this.ready = true;
      this.epoch += 1;
      this.emit();
    });
  }

  deactivate(view) {
    if (this.view !== view) return;
    this.view = null;
    if (this.pending?.view === view) this.pending = null;
    this.emit();
  }

  // A controller that replaces the style itself (the live map's basemap menu)
  // reports the new identity so the next view change compares against it.
  noteStyle(styleKey) {
    this.stopStyleFallback?.();
    this.styleError = null;
    this.styleKey = styleKey;
    this.styleToken += 1;
  }

  // ── overlays ───────────────────────────────────────────────────────────────
  setInsets(insets) {
    const next = {
      top: Math.max(0, Math.round(insets?.top || 0)),
      right: Math.max(0, Math.round(insets?.right || 0)),
      bottom: Math.max(0, Math.round(insets?.bottom || 0)),
      left: Math.max(0, Math.round(insets?.left || 0)),
    };
    if (sameInsets(next, this.insets)) return;
    this.insets = next;
    this.emit();
  }

  cameraOffset() {
    return insetOffset(this.insets);
  }

  flyTo({ center, zoom = undefined, minZoom = undefined, duration = 700 }) {
    if (!this.map || !center) return;
    const offset = this.cameraOffset();
    const targetZoom = zoom ?? Math.max(this.map.getZoom(), minZoom ?? 0);
    this.map.easeTo({ center, zoom: targetZoom, duration, ...(offset ? { offset } : {}) });
  }

  fitBounds(bounds, { maxZoom = 13, duration = 700 } = {}) {
    if (!this.map || !bounds) return;
    const { top, right, bottom, left } = this.insets;
    this.map.fitBounds(bounds, {
      maxZoom,
      duration,
      padding: { top: top + 40, right: right + 40, bottom: bottom + 40, left: left + 40 },
    });
  }

  setSlots(slots) {
    if (slots.toggles === this.slots.toggles && slots.panels === this.slots.panels) return;
    this.slots = slots;
    this.emit();
  }

  // Element laid over the whole map box (see SharedMapHost), for panels that
  // float on the map itself rather than in a view's frame: the pin information
  // panel. Their offsets are the insets, measured against the same box.
  setOverlay(node) {
    if (node === this.overlay) return;
    this.overlay = node;
    this.emit();
  }

  // ── evidence rows drawn by the evidence views ──────────────────────────────
  setEvidence(rows) {
    const next = {
      observations: rows.observations || EMPTY_ROWS,
      airports: rows.airports || EMPTY_ROWS,
      assets: rows.assets || EMPTY_ROWS,
      routes: rows.routes || EMPTY_ROWS,
      // Whether the rows are diagnostic/sample data; the map says so when they are.
      diagnostic: rows.diagnostic !== false,
    };
    const current = this.evidence;
    if (
      sameRows(next.observations, current.observations) && sameRows(next.airports, current.airports)
      && sameRows(next.assets, current.assets) && sameRows(next.routes, current.routes)
      && next.diagnostic === current.diagnostic
    ) return;
    this.evidence = next;
    this.emit();
  }

  destroy() {
    this.styleToken += 1;
    this.listeners.clear();
    if (this.map) {
      try { this.map.remove(); } catch { /* already removed */ }
    }
    this.map = null;
    this.ready = false;
    this.view = null;
  }
}
