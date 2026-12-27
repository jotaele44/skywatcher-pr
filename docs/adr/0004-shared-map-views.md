# ADR-0004: One full-window map; map pages are views of it

- **Status:** Accepted
- **Amends:** [ADR-0002](0002-interactive-airspace-console.md) §1 (the console builds and owns its map),
  [ADR-0003](0003-live-public-feed-map.md) §1 (the live map builds and owns its map)
- **Implements:** `thehub-pr` ADR 0020 (spatial-first and data-first profiles) and GUI standard §4.1
- **Production UI owner:** `thehub-pr` (unchanged)

## Context

Six pages drew a map: Observations, Routes, Airports, Aircraft Spatial Truth, the
Interactive Console and Live Airspace (the Command Dashboard embedded a seventh).
Each built its own MapLibre map inside the page column, 260–480 px tall on the
evidence pages, and destroyed it on navigation. The sidebar and the status strip
took their width and height from the map. Three unrelated engines did the work.

The federation standard for map applications is that the map is the backdrop: it
fills the window, and navigation, filters, tables and tools are laid over it.

## Decision

1. **One map instance.** `frontend/src/map/sharedMapStore.js` builds one
   `maplibregl.Map` on the first map view, in a fixed, full-window host mounted by
   `Layout.jsx`, and keeps it for the session. Nothing in the application changes
   the size of that element.
2. **Routes are unchanged and name the views.** `frontend/src/map/views.js` lists
   them: `/live`, `/console`, `/observations`, `/routes`, `/airports`,
   `/spatial-truth`. No route redirects. Every other route is a data-first page and
   keeps its padded, scrolling layout; the map is hidden and inert there, not
   destroyed.
3. **The basemap follows the view.** A view names a basemap by a style key. The
   style is replaced only when the key changes; the store then signals the
   controllers to reinstall their layers. The camera is shared across views.
4. **Controllers attach to the map; they do not own it.**
   - Evidence layers and the map tools (`PuertoRicoMapShell.jsx`, now a
     persistent host rather than a map component; `map/evidenceLayers.js`).
   - `LiveMapEngine` accepts an existing `map`.
   - `createMapRuntime` accepts an existing `map`.
   Each removes exactly its own layers, sources, controls and handlers on
   `destroy()`. Without a `map` argument the last two still build their own, as
   before.
5. **Chrome is overlay.** `components/overlay/` holds the view frame and the
   shell context. The panel, its toggle and the remembered open/closed state
   are the shared overlay components of `@pr-federation/react` (since the
   2026-12 migration; before that they were local copies in the same folder). A closed panel is `hidden` and `inert`. Panels report
   the area they leave free; camera moves are offset into that area. The sidebar
   collapses to a rail. "Map only" hides all chrome; a visible button, `Esc` and
   `Alt+M` restore it. Stacking uses the federation `--fd-layer-*` values.
   Panels that float on the map itself rather than in a view's frame (the pin
   information panel) go in the host's overlay layer (`.shared-map-overlay`,
   published as the store's `overlay`): it covers the whole map box above the
   canvas and the map controls, outside MapLibre's own container, takes no
   pointer events itself, and its panels are placed by the same insets.
6. **A page's filters filter the map.** An evidence page hands the shared map its
   filtered rows. Tables with unmapped columns stay tables, inside a panel.
7. **The Command Dashboard has no map.** It links to the map views.

## The console stays offline

ADR-0002's rule is unchanged and is enforced in the store, not by convention:

- the console view names the `local-blank-diagnostic` basemap and is flagged
  `offline`; the style is passed through `assertOfflineStyle` before it is applied
  and again after it loads. A failure is shown as an error; the view is not
  marked ready.
- a direct load of `/console` creates the map on the blank style, so no tile is
  ever requested;
- on arrival from a networked view the style is replaced with `diff: false`,
  which drops every networked source, and the other controllers have already
  removed their layers.

Measured in Chromium, direct load and arrival from `/live`, with pan and zoom:
zero requests to any host other than the application's own.

## Consequences

- The console map no longer uses `cooperativeGestures`. That option exists for a
  map inside a scrolling page; the map is now the backdrop and nothing scrolls
  over it.
- Saved viewports (`/live`, `/console`) are used only when that view creates the
  map. After that the camera carries over between views.
- The live map is flat and north-up; it sets pitch and rotation limits on entry
  and restores them on exit, because Terrain on the evidence views needs pitch.
- Fullscreen on `/live` is requested on the document, since the map is no longer
  a child of the page.
- The console's SVG fallback map is removed. Without WebGL the console shows the
  runtime error and its panels.
- The map tools moved from the Dashboard to the evidence views. Their state
  (layer chips, GIS session, tool selection) survives moving between views.
- Not done here: the overlay components are local to this repository. Moving
  them to the shared `@pr-federation/react` package is a later change in the hub.
