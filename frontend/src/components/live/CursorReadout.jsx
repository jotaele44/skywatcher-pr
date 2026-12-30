import React, { useEffect, useRef, useState } from "react";
import { bearingDeg, distanceNm, formatAltitude, formatDistanceNm } from "@/live/aircraftModel";
import { createElevationLookup } from "@/live/elevation";
import { toMgrs } from "@/live/mgrs";
import { useSignal } from "@/live/signal";

const elevation = createElevationLookup();

/** Position under the mouse; without a mouse, the middle of the map. */
export default function CursorReadout({ pointer, center, home, units }) {
  const pointed = useSignal(pointer);
  const at = pointed || center;
  const [ground, setGround] = useState(/** @type {{key: string, meters: number | null} | null} */ (null));
  const key = at ? `${at[0].toFixed(4)},${at[1].toFixed(4)}` : "";
  const latest = useRef(key);
  latest.current = key;
  useEffect(() => {
    if (!key) return undefined;
    const timer = setTimeout(async () => {
      const [lon, lat] = key.split(",").map(Number);
      const meters = await elevation(lon, lat);
      if (latest.current === key) setGround({ key, meters });
    }, 200);
    return () => clearTimeout(timer);
  }, [key]);
  if (!at) return null;
  const [lon, lat] = at;
  const away = distanceNm(home[1], home[0], lat, lon);
  const height = ground?.key !== key ? "…" : ground.meters === null ? "unavailable" : ground.meters <= 0 ? "sea level" : formatAltitude(ground.meters / 0.3048, units);
  return (
    <div aria-label={pointed ? "Cursor position" : "Map centre position"} role="group" className="rounded-md border border-white/15 bg-slate-900/80 px-2 py-1 font-mono text-[11px] leading-snug text-slate-200">
      <p>{lat.toFixed(5)}, {lon.toFixed(5)}{pointed ? "" : " (centre)"}</p>
      <p>{toMgrs(lat, lon)}</p>
      <p>{formatDistanceNm(away, units)} at {String(Math.round(bearingDeg(home[1], home[0], lat, lon)) % 360).padStart(3, "0")}° from home</p>
      <p>Ground {height}</p>
    </div>
  );
}
