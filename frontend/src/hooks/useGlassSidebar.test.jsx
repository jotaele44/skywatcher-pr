import { renderHook, act } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { useGlassSidebar } from "./useGlassSidebar";

describe("swipe to close", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.matchMedia = (query) => ({ matches: true, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
  });

  it("closes the mobile overlay on a leftward swipe of 60px or more", () => {
    const { result } = renderHook(() => useGlassSidebar());
    act(() => result.current.setOpen(true));
    act(() => result.current.swipe.onTouchStart({ target: document.createElement("div"), touches: [{ clientX: 200 }] }));
    act(() => result.current.swipe.onTouchEnd({ changedTouches: [{ clientX: 100 }] }));
    expect(result.current.open).toBe(false);
  });

  it("ignores a drag that starts on the opacity slider", () => {
    const { result } = renderHook(() => useGlassSidebar());
    act(() => result.current.setOpen(true));
    const slider = document.createElement("input");
    slider.type = "range";
    act(() => result.current.swipe.onTouchStart({ target: slider, touches: [{ clientX: 200 }] }));
    act(() => result.current.swipe.onTouchEnd({ changedTouches: [{ clientX: 100 }] }));
    expect(result.current.open).toBe(true);
  });
});
