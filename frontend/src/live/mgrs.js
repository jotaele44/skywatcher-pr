// Latitude/longitude to an MGRS grid reference (WGS 84), for the cursor readout.
const A = 6378137;
const F = 1 / 298.257223563;
const K0 = 0.9996;
const BANDS = "CDEFGHJKLMNPQRSTUVWX";
const COLUMNS = ["ABCDEFGH", "JKLMNPQR", "STUVWXYZ"];
const ROWS = "ABCDEFGHJKLMNPQRSTUV";

function zoneOf(lat, lon) {
  if (lat >= 56 && lat < 64 && lon >= 3 && lon < 12) return 32;
  if (lat >= 72 && lon >= 0 && lon < 42) return lon < 9 ? 31 : lon < 21 ? 33 : lon < 33 ? 35 : 37;
  return Math.min(60, Math.floor((lon + 180) / 6) + 1);
}

export function toUtm(lat, lon) {
  const zone = zoneOf(lat, lon);
  const rad = Math.PI / 180;
  const e2 = F * (2 - F);
  const ep2 = e2 / (1 - e2);
  const phi = lat * rad;
  const n = A / Math.sqrt(1 - e2 * Math.sin(phi) ** 2);
  const t = Math.tan(phi) ** 2;
  const c = ep2 * Math.cos(phi) ** 2;
  const a = Math.cos(phi) * (lon - (zone * 6 - 183)) * rad;
  const m = A * (
    (1 - e2 / 4 - (3 * e2 ** 2) / 64 - (5 * e2 ** 3) / 256) * phi
    - ((3 * e2) / 8 + (3 * e2 ** 2) / 32 + (45 * e2 ** 3) / 1024) * Math.sin(2 * phi)
    + ((15 * e2 ** 2) / 256 + (45 * e2 ** 3) / 1024) * Math.sin(4 * phi)
    - ((35 * e2 ** 3) / 3072) * Math.sin(6 * phi)
  );
  const easting = K0 * n * (a + ((1 - t + c) * a ** 3) / 6 + ((5 - 18 * t + t ** 2 + 72 * c - 58 * ep2) * a ** 5) / 120) + 500000;
  const north = K0 * (m + n * Math.tan(phi) * (
    a ** 2 / 2 + ((5 - t + 9 * c + 4 * c ** 2) * a ** 4) / 24
    + ((61 - 58 * t + t ** 2 + 600 * c - 330 * ep2) * a ** 6) / 720
  ));
  return { zone, easting, northing: lat < 0 ? north + 1e7 : north };
}

/** e.g. "19QHA 05432 41234"; empty outside MGRS's -80 to 84 degrees. */
export function toMgrs(lat, lon) {
  if (!(lat >= -80 && lat < 84) || !(Math.abs(lon) <= 180)) return "";
  const { zone, easting, northing } = toUtm(lat, lon === 180 ? -180 : lon);
  const e = Math.floor(easting);
  const n = Math.floor(northing);
  const band = BANDS[Math.min(19, Math.floor((lat + 80) / 8))];
  const column = COLUMNS[(zone - 1) % 3][Math.floor(e / 100000) - 1];
  const row = ROWS[(Math.floor(n / 100000) + (zone % 2 ? 0 : 5)) % 20];
  const digits = (value) => String(value % 100000).padStart(5, "0");
  return `${zone}${band}${column}${row} ${digits(e)} ${digits(n)}`;
}
