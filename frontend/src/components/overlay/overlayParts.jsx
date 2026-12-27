import React from "react";
import { FederationOverlayPanel, FederationOverlayToggle } from "@pr-federation/react";

// The overlay panel and its toggle are the shared components of
// @pr-federation/react (hub FEDERATION_GUI_STANDARD.md section 4.1). This file
// adds only this application's wording for the close button ("Close Layers").
export function OverlayPanel({ title, ...props }) {
  return <FederationOverlayPanel title={title} closeLabel={`Close ${title}`} {...props} />;
}

export const OverlayToggle = FederationOverlayToggle;
