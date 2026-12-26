// Local qualification adaptation of canonical Spiderweb #568 storage test (ebe3cafa).
import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { BOOKMARK_STORAGE_KEY, readBookmarks, saveBookmark } from "../../lib/gis/mapState";
import { GisViewerControls, useGisViewer } from "./GisViewerControls";
const view = { center: [-66.5, 18.2], zoom: 9, bearing: 0, pitch: 0, layers: {} };
function makeOptions() {
    const map = {
        getCenter: () => ({ lng: view.center[0], lat: view.center[1] }),
        getZoom: () => view.zoom,
        getBearing: () => view.bearing,
        getPitch: () => view.pitch,
    };
    return {
        mapRef: { current: map },
        mapReady: false,
        client: { catalog: () => Promise.resolve({ layers: [] }) },
        producerRepo: "skywatcher-pr",
        homeView: { center: view.center, zoom: view.zoom },
        activeLayers: [],
        sourceIdFor: () => null,
        applyLayerVisibility: vi.fn(),
    };
}
function replaceGlobalStorage(descriptor, run) {
    const prior = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
    try {
        if (descriptor)
            Object.defineProperty(globalThis, "localStorage", { configurable: true, ...descriptor });
        else
            Reflect.deleteProperty(globalThis, "localStorage");
        run();
    }
    finally {
        if (prior)
            Object.defineProperty(globalThis, "localStorage", prior);
        else
            Reflect.deleteProperty(globalThis, "localStorage");
    }
}
function Viewer({ options }) {
    return <GisViewerControls {...useGisViewer(options)}/>;
}
describe("canonical viewer bookmark capability", () => {
    it("renders the viewer even when the storage global is unavailable", async () => {
        const options = makeOptions();
        replaceGlobalStorage(null, () => {
            expect(globalThis.localStorage).toBeUndefined();
            const { result, unmount } = renderHook(() => useGisViewer(options));
            expect(result.current.bookmarks).toEqual([]);
            expect(result.current.bookmarksAvailable).toBe(false);
            expect(result.current.saveBookmark("New")).toBe(false);
            expect(() => result.current.deleteBookmark("New")).not.toThrow();
            unmount();
        });
        await act(() => Promise.resolve());
    });
    it("contains a throwing localStorage getter rather than crashing the viewer", async () => {
        const options = makeOptions();
        replaceGlobalStorage({ get() { throw new DOMException("unavailable", "SecurityError"); } }, () => {
            const { unmount } = render(<Viewer options={options}/>);
            expect(screen.getByRole("status").textContent).toContain("Bookmark storage unavailable");
            expect(screen.getByRole("button", { name: "Save bookmark" }).disabled).toBe(true);
            expect(screen.getByRole("button", { name: "Save view to URL" }).disabled).toBe(false);
            unmount();
        });
        await act(() => Promise.resolve());
    });
    it("obeys explicit null without reading or writing ambient storage", async () => {
        const options = { ...makeOptions(), bookmarkStorage: null };
        const getter = vi.fn(() => { throw new Error("ambient storage accessed"); });
        replaceGlobalStorage({ get: getter }, () => {
            const { result, unmount } = renderHook(() => useGisViewer(options));
            expect(result.current.bookmarksAvailable).toBe(false);
            expect(result.current.saveBookmark("New")).toBe(false);
            result.current.deleteBookmark("Existing");
            expect(getter).not.toHaveBeenCalled();
            unmount();
        });
        await act(() => Promise.resolve());
    });
    it("retains readable bookmarks, the unsaved name, and disables mutation on write failure", async () => {
        const data = new Map();
        const storage = { getItem: (key) => data.get(key) ?? null, setItem: (key, value) => void data.set(key, value) };
        saveBookmark(storage, "Existing", view);
        const blocked = { getItem: storage.getItem, setItem: vi.fn(() => { throw new Error("quota"); }) };
        const options = { ...makeOptions(), bookmarkStorage: blocked };
        render(<Viewer options={options}/>);
        await act(() => Promise.resolve());
        const input = screen.getByRole("textbox", { name: "Bookmark name" });
        fireEvent.change(input, { target: { value: "Unsaved" } });
        fireEvent.click(screen.getByRole("button", { name: "Save bookmark" }));
        expect(screen.getByRole("status").textContent).toContain("Bookmark storage unavailable");
        expect(input.value).toBe("Unsaved");
        expect(input.disabled).toBe(true);
        expect(screen.getByRole("button", { name: "Delete bookmark Existing" }).disabled).toBe(true);
        expect(readBookmarks(storage).map((b) => b.name)).toEqual(["Existing"]);
        expect(blocked.setItem).toHaveBeenCalledTimes(1);
        expect(data.get(BOOKMARK_STORAGE_KEY)).toContain("Existing");
    });
    it("keeps the unsaved name visible after a silent storage no-op", async () => {
        const value = JSON.stringify([{ name: "Existing", savedAt: "2026-10-31T00:00:00Z", state: view }]);
        const storage = { getItem: () => value, setItem: vi.fn() };
        render(<Viewer options={{ ...makeOptions(), bookmarkStorage: storage }}/>);
        await act(() => Promise.resolve());
        const input = screen.getByRole("textbox", { name: "Bookmark name" });
        fireEvent.change(input, { target: { value: "Unsaved" } });
        fireEvent.click(screen.getByRole("button", { name: "Save bookmark" }));
        expect(screen.getByRole("status").textContent).toContain("Bookmark storage unavailable");
        expect(input.value).toBe("Unsaved");
        expect(input.disabled).toBe(true);
        expect(screen.queryByRole("button", { name: "Unsaved" })).toBeNull();
        expect(storage.setItem).toHaveBeenCalledTimes(1);
    });
    it("drops access to a prior store when the host revokes the capability", async () => {
        const data = new Map();
        const storage = { getItem: (key) => data.get(key) ?? null, setItem: vi.fn((key, value) => void data.set(key, value)) };
        saveBookmark(storage, "Existing", view);
        const options = makeOptions();
        const { result, rerender } = renderHook(({ bookmarkStorage }) => useGisViewer({ ...options, bookmarkStorage }), { initialProps: { bookmarkStorage: storage } });
        await act(() => Promise.resolve());
        expect(result.current.bookmarks.map((b) => b.name)).toEqual(["Existing"]);
        rerender({ bookmarkStorage: null });
        expect(result.current.bookmarksAvailable).toBe(false);
        expect(result.current.bookmarks).toEqual([]);
        expect(result.current.saveBookmark("New")).toBe(false);
        expect(storage.setItem).toHaveBeenCalledTimes(1);
    });
});
