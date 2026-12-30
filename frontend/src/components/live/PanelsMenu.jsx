import React, { useState } from "react";
import { Link2, Maximize2 } from "lucide-react";
import Panel from "./Panel";
import { PANELS } from "@/live/liveSettings";

/** One place to show or hide everything that lies over the map. */
export default function PanelsMenu({ panels, onToggle, onMapOnly, onClose }) {
  const [copied, setCopied] = useState(/** @type {string | null} */ (null));
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied("Link copied.");
    } catch {
      setCopied("Copying is blocked here; copy the page address instead.");
    }
  };
  const button = "flex items-center gap-1.5 rounded border border-white/20 px-2 py-1 hover:bg-white/10";
  return (
    <Panel title="Panels" className="w-64" onClose={onClose}>
      <ul className="space-y-1">
        {PANELS.map((panel) => (
          <li key={panel.id}>
            <label className="flex items-center gap-2">
              <input type="checkbox" className="accent-indigo-400" checked={Boolean(panels[panel.id])} onChange={() => onToggle(panel.id)} />
              {panel.label}
            </label>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap gap-1.5 border-t border-white/10 pt-3">
        <button type="button" onClick={onMapOnly} className={button}><Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />Hide everything</button>
        <button type="button" onClick={copy} className={button}><Link2 className="h-3.5 w-3.5" aria-hidden="true" />Copy link to this view</button>
      </div>
      {copied && <p role="status" className="mt-2 text-[12px] text-slate-300">{copied}</p>}
    </Panel>
  );
}
