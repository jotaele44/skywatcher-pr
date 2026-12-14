import { useCallback, useEffect, useMemo, useState } from "react";

function read(storageKey, ids, defaultOpen) {
  try {
    const raw = globalThis.localStorage?.getItem(storageKey);
    const parsed = raw ? JSON.parse(raw) : null;
    if (Array.isArray(parsed)) return parsed.filter((id) => ids.includes(id));
  } catch {
    // Unreadable preference: fall back to the default.
  }
  return defaultOpen.filter((id) => ids.includes(id));
}

/**
 * Open/closed state for a group of overlay panels.
 *
 * Panels are closed unless listed in `defaultOpen`, so a view opens on the
 * map. The set of open panels is remembered per `storageKey`. In `exclusive` mode (phones, and
 * docks that only fit one panel) opening a panel closes the others.
 */
export function useOverlayLayout(storageKey, ids, { exclusive = false, defaultOpen = [] } = {}) {
  const idList = ids.join("|");
  const [open, setOpen] = useState(() => read(storageKey, ids, defaultOpen));

  useEffect(() => {
    try {
      globalThis.localStorage?.setItem(storageKey, JSON.stringify(open));
    } catch {
      // Storage unavailable: the state still works for this visit.
    }
  }, [storageKey, open]);

  // Keep at most one panel when exclusivity is switched on (e.g. on rotate).
  useEffect(() => {
    if (exclusive) setOpen((current) => (current.length > 1 ? current.slice(-1) : current));
  }, [exclusive]);

  const isOpen = useCallback((id) => open.includes(id), [open]);
  const openPanel = useCallback((id) => {
    setOpen((current) => {
      if (current.includes(id)) return current;
      return exclusive ? [id] : [...current, id];
    });
  }, [exclusive]);
  const close = useCallback((id) => setOpen((current) => current.filter((entry) => entry !== id)), []);
  const toggle = useCallback((id) => {
    setOpen((current) => {
      if (current.includes(id)) return current.filter((entry) => entry !== id);
      return exclusive ? [id] : [...current, id];
    });
  }, [exclusive]);
  const closeAll = useCallback(() => setOpen([]), []);

  return useMemo(
    () => ({ isOpen, anyOpen: open.some((id) => idList.split("|").includes(id)), toggle, open: openPanel, close, closeAll }),
    [isOpen, open, idList, toggle, openPanel, close, closeAll],
  );
}
