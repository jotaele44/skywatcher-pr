import { describe, expect, it, vi } from "vitest";
import { plainStyleOnFailure } from "./styleFallback";

function fakeMap() {
  const handlers = {};
  return {
    setStyle: vi.fn(),
    on: (name, handler) => { (handlers[name] ||= new Set()).add(handler); },
    off: (name, handler) => handlers[name]?.delete(handler),
    fire: (name, event) => [...(handlers[name] || [])].forEach((handler) => handler(event)),
  };
}

describe("plainStyleOnFailure", () => {
  it("gives the map a plain background when its style URL fails, once", () => {
    const map = fakeMap();
    const onFailed = vi.fn();
    plainStyleOnFailure(map, onFailed);
    map.fire("error", { sourceId: "sw-base", error: new Error("tile 404") });
    expect(onFailed).not.toHaveBeenCalled();
    map.fire("error", { error: new Error("Failed to fetch") });
    map.fire("error", { error: new Error("again") });
    expect(onFailed.mock.calls).toEqual([["Failed to fetch"]]);
    expect(map.setStyle).toHaveBeenCalledTimes(1);
    expect(map.setStyle.mock.calls[0][0].sources).toEqual({});
  });

  it("does nothing once the style has loaded", () => {
    const map = fakeMap();
    const onFailed = vi.fn();
    plainStyleOnFailure(map, onFailed);
    map.fire("style.load");
    map.fire("error", { error: new Error("sprite") });
    expect(onFailed).not.toHaveBeenCalled();
  });
});
