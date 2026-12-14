import React from "react";
import { X } from "lucide-react";
import { inertProps } from "@/map/SharedMap";

export const overlayPanelId = (id) => `overlay-panel-${id}`;
export const overlayToggleId = (id) => `overlay-toggle-${id}`;

// A floating, non-modal panel over the map. Closed panels stay mounted (their
// state survives) but are hidden and inert, so they take no focus and are not
// announced. Closing returns focus to the button that opened the panel.
export function OverlayPanel({ id, title, open, onClose, children, className = "", bodyClassName = "", keepMounted = true }) {
  const close = () => {
    onClose?.();
    document.getElementById(overlayToggleId(id))?.focus();
  };
  return (
    <section
      id={overlayPanelId(id)}
      aria-label={title}
      className={`ov-panel ${className}`}
      hidden={!open}
      {...inertProps(!open)}
    >
      <header className="ov-panel-head">
        <h2 className="ov-panel-title">{title}</h2>
        <button type="button" className="ov-panel-close" onClick={close} aria-label={`Close ${title}`}>
          <X className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </header>
      <div className={`ov-panel-body scrollbar-thin ${bodyClassName}`}>
        {(open || keepMounted) && children}
      </div>
    </section>
  );
}

export function OverlayToggle({ id, label, icon: Icon, open, onToggle }) {
  return (
    <button
      type="button"
      id={overlayToggleId(id)}
      className="ov-toggle"
      aria-pressed={open}
      aria-controls={overlayPanelId(id)}
      onClick={onToggle}
    >
      {Icon && <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />}
      <span>{label}</span>
    </button>
  );
}
