// A value that changes with every mouse move or map frame. Only the components
// that subscribe re-render, not the whole page.
import { useSyncExternalStore } from "react";

export function createSignal(initial) {
  let value = initial;
  const listeners = new Set();
  return {
    get: () => value,
    set(next) {
      value = next;
      for (const listener of listeners) listener();
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

export const useSignal = (signal) => useSyncExternalStore(signal.subscribe, signal.get, signal.get);
