import { createContext, useContext } from "react";

// What the application frame tells a map view about itself.
export const ShellContext = createContext({
  spatial: false,
  compact: false,
  immersive: false,
  setImmersive: (_value) => {},
  // Hide the frame's own navigation (status strip, sidebar) and keep the view.
  setNavHidden: (_value) => {},
});

export const useShell = () => useContext(ShellContext);
