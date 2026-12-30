import React from "react";
import { X } from "lucide-react";

/** Frame of one panel in the right-hand stack of the live map. */
export default function Panel({ title, closeLabel = `Close ${title.toLowerCase()}`, onClose, className = "w-80", children }) {
  return (
    <div role="dialog" aria-label={title} className={`pointer-events-auto max-w-full shrink-0 rounded-md border border-white/10 bg-[#283048]/95 p-3 text-[13px] text-slate-100 shadow-xl ${className}`}>
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-bold">{title}</h2>
        <button type="button" onClick={onClose} aria-label={closeLabel} className="rounded p-1 hover:bg-white/10"><X className="h-4 w-4" /></button>
      </div>
      {children}
    </div>
  );
}
