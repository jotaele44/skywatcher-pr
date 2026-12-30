// Ground height under the cursor, read from the same public elevation tiles the
// 3D terrain uses. One tile is about 20 km across, so moving the mouse around
// rarely needs another one.
export const TERRAIN_DEM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png";
export const TERRAIN_ATTRIBUTION = 'Elevation: <a href="https://registry.opendata.aws/terrain-tiles/">Terrain Tiles</a>';
const ZOOM = 11;
const SIZE = 256;
const KEEP = 24;

export function tilePixel(lon, lat, zoom = ZOOM) {
  const phi = (Math.max(-85, Math.min(85, lat)) * Math.PI) / 180;
  const n = 2 ** zoom;
  const x = (((lon + 180) / 360) % 1) * n;
  const y = ((1 - Math.asinh(Math.tan(phi)) / Math.PI) / 2) * n;
  return { x: Math.floor(x), y: Math.floor(y), px: Math.floor((x % 1) * SIZE), py: Math.floor((y % 1) * SIZE) };
}

export const decodeTerrarium = (r, g, b) => r * 256 + g + b / 256 - 32768;

async function loadTile(url) {
  const response = await fetch(url, { credentials: "omit" });
  if (!response.ok) throw new Error(`elevation tile HTTP ${response.status}`);
  const image = await createImageBitmap(await response.blob(), { premultiplyAlpha: "none", colorSpaceConversion: "none" });
  const canvas = document.createElement("canvas");
  canvas.width = SIZE;
  canvas.height = SIZE;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(image, 0, 0);
  return ctx.getImageData(0, 0, SIZE, SIZE).data;
}

/** Looks up ground height in metres; resolves to null when it is unavailable. */
export function createElevationLookup(load = loadTile) {
  const tiles = new Map();
  return async (lon, lat) => {
    const { x, y, px, py } = tilePixel(lon, lat);
    const url = TERRAIN_DEM_URL.replace("{z}", String(ZOOM)).replace("{x}", String(x)).replace("{y}", String(y));
    if (!tiles.has(url)) {
      tiles.set(url, load(url));
      if (tiles.size > KEEP) tiles.delete(tiles.keys().next().value);
    }
    try {
      const data = await tiles.get(url);
      const i = (py * SIZE + px) * 4;
      return decodeTerrarium(data[i], data[i + 1], data[i + 2]);
    } catch {
      tiles.delete(url); // try again next time
      return null;
    }
  };
}
