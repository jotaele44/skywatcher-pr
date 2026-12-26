// Mirrored from spiderweb-pr server/frontend/src/spatial/gis/mapState.ts (jotaele44/spiderweb-pr#435),
// transpiled to JavaScript for this JSX dashboard. Keep behaviour identical to the source;
// change the TypeScript original first, then re-mirror.
// LOCAL REVIEW CANDIDATE: #568 ebe3cafa; canonical activation withheld.
/**
 * Saved map state ("Salvar"): camera + active layers + per-layer opacity,
 * serialised into the URL hash so a view can be shared or restored, plus named
 * bookmarks in localStorage. Pure apart from the Storage argument.
 *
 * Hash format: `#map=<zoom>/<lat>/<lon>/<bearing>/<pitch>&layers=<id>:<opacity>,...`
 */
export const BOOKMARK_STORAGE_KEY = "skywatcher_gis_bookmarks";
const LAYER_ID = /^[a-z0-9_]+$/;
function finite(value, min, max) {
    return Number.isFinite(value) && value >= min && value <= max ? value : null;
}
export function encodeMapState(state) {
    const [lon, lat] = state.center;
    const camera = [
        state.zoom.toFixed(2),
        lat.toFixed(5),
        lon.toFixed(5),
        Math.round(state.bearing).toString(),
        Math.round(state.pitch).toString(),
    ].join("/");
    const layers = Object.entries(state.layers)
        .filter(([id]) => LAYER_ID.test(id))
        .map(([id, opacity]) => `${id}:${Math.round(Math.min(1, Math.max(0, opacity)) * 100) / 100}`)
        .join(",");
    return `map=${camera}&layers=${layers}`;
}
export function decodeMapState(hash) {
    const params = new URLSearchParams(hash.replace(/^#/, ""));
    const camera = params.get("map");
    if (!camera)
        return null;
    const parts = camera.split("/").map(Number);
    if (parts.length !== 5)
        return null;
    const zoom = finite(parts[0], 0, 24);
    const lat = finite(parts[1], -90, 90);
    const lon = finite(parts[2], -180, 180);
    const bearing = finite(parts[3], -360, 360);
    const pitch = finite(parts[4], 0, 85);
    if (zoom === null || lat === null || lon === null || bearing === null || pitch === null)
        return null;
    const layers = {};
    for (const entry of (params.get("layers") ?? "").split(",")) {
        if (!entry)
            continue;
        const [id, rawOpacity] = entry.split(":");
        const opacity = finite(Number(rawOpacity ?? "1"), 0, 1);
        if (LAYER_ID.test(id) && opacity !== null)
            layers[id] = opacity;
    }
    return { center: [lon, lat], zoom, bearing, pitch, layers };
}
/** Accessing the property itself can throw or be absent in native/private views. */
export function resolveBookmarkStorage() {
    try {
        return globalThis.localStorage ?? null;
    }
    catch {
        return null;
    }
}
function isRecord(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
}
function isBoundedNumber(value, min, max) {
    return typeof value === "number" && finite(value, min, max) !== null;
}
/** Validate the persisted state directly: URL encoding rounds and drops invalid fields. */
function isMapViewState(state) {
    return isRecord(state) && Array.isArray(state.center) && state.center.length === 2 &&
        isBoundedNumber(state.center[0], -180, 180) && isBoundedNumber(state.center[1], -90, 90) &&
        isBoundedNumber(state.zoom, 0, 24) && isBoundedNumber(state.bearing, -360, 360) &&
        isBoundedNumber(state.pitch, 0, 85) && isRecord(state.layers) &&
        Object.entries(state.layers).every(([id, value]) => LAYER_ID.test(id) && isBoundedNumber(value, 0, 1));
}
function isBookmark(item) {
    return isRecord(item) && typeof item.name === "string" && item.name.trim().length > 0 &&
        typeof item.savedAt === "string" && Number.isFinite(Date.parse(item.savedAt)) &&
        isMapViewState(item.state);
}
/** Read failures are distinct from a successfully read empty store. */
export function readBookmarkResult(storage) {
    if (!storage)
        return { bookmarks: [], available: false };
    try {
        const raw = JSON.parse(storage.getItem(BOOKMARK_STORAGE_KEY) ?? "[]");
        if (!Array.isArray(raw))
            return { bookmarks: [], available: false };
        const bookmarks = raw.filter(isBookmark);
        // Preserve readable entries, but never overwrite a partially malformed store.
        const uniqueNames = new Set(bookmarks.map((bookmark) => bookmark.name)).size === bookmarks.length;
        return { bookmarks, available: bookmarks.length === raw.length && uniqueNames };
    }
    catch {
        return { bookmarks: [], available: false };
    }
}
export function readBookmarks(storage) {
    return readBookmarkResult(storage).bookmarks;
}
function writeBookmarkResult(storage, previous, next) {
    try {
        const serialized = JSON.stringify(next);
        storage.setItem(BOOKMARK_STORAGE_KEY, serialized);
        // Injected stores can silently discard writes or revoke read access. Never
        // report success without byte agreement, and never roll back an ambiguous
        // write (another owner may already have changed the store).
        if (storage.getItem(BOOKMARK_STORAGE_KEY) !== serialized) {
            return { bookmarks: previous.bookmarks, available: false };
        }
        return { bookmarks: next, available: true };
    }
    catch {
        // Do not present an unsuccessful write as a saved/deleted bookmark.
        return { bookmarks: previous.bookmarks, available: false };
    }
}
export function saveBookmarkResult(storage, name, state, now = new Date()) {
    const previous = readBookmarkResult(storage);
    const trimmed = name.trim();
    if (!storage || !previous.available || !trimmed)
        return previous;
    if (!isMapViewState(state) || !Number.isFinite(now.getTime())) {
        return { bookmarks: previous.bookmarks, available: false };
    }
    const next = [
        ...previous.bookmarks.filter((bookmark) => bookmark.name !== trimmed),
        { name: trimmed, savedAt: now.toISOString(), state },
    ];
    return writeBookmarkResult(storage, previous, next);
}
/** Compatibility API for callers that only need the resulting bookmark list. */
export function saveBookmark(storage, name, state, now = new Date()) {
    return saveBookmarkResult(storage, name, state, now).bookmarks;
}
export function deleteBookmarkResult(storage, name) {
    const previous = readBookmarkResult(storage);
    if (!storage || !previous.available)
        return previous;
    const next = previous.bookmarks.filter((bookmark) => bookmark.name !== name);
    return writeBookmarkResult(storage, previous, next);
}
export function deleteBookmark(storage, name) {
    return deleteBookmarkResult(storage, name).bookmarks;
}
