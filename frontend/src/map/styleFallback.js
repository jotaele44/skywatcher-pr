// A basemap that is a style URL can fail to load (offline, provider down). MapLibre
// then has no style at all, and nothing that lies on the map can be drawn either.
const PLAIN_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#0f172a" } }],
};

/**
 * Call right after a style URL was given to the map: if it fails, the map gets a
 * plain background so its overlays still show, and `onFailed` is told why.
 *
 * @param {any} map
 * @param {(message: string) => void} onFailed
 * @param {any} [style] - plain style to use instead
 */
export function plainStyleOnFailure(map, onFailed, style = PLAIN_STYLE) {
  const stop = () => {
    map.off("error", fail);
    map.off("style.load", stop);
  };
  const fail = (event) => {
    if (event?.sourceId || event?.source) return; // a tile, not the style
    stop();
    onFailed(event?.error?.message || "the style could not be loaded");
    map.setStyle(style, { diff: false });
  };
  map.on("error", fail);
  map.on("style.load", stop);
  return stop;
}
