import { describe, expect, it, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { axe } from "vitest-axe";
import MapViewFrame from "./MapViewFrame";
import { SharedMapProvider } from "@/map/SharedMap";
import { SharedMapStore } from "@/map/sharedMapStore";

const panels = [
  { id: "filters", label: "Filters", placement: "side", render: () => <p>filter body</p> },
  { id: "records", label: "Records", placement: "bottom", defaultOpen: true, render: () => <p>records body</p> },
  { id: "details", label: "Details", placement: "bottom", render: () => <p>details body</p> },
];

function renderFrame() {
  const store = new SharedMapStore();
  const view = render(
    <SharedMapProvider store={store}>
      <MapViewFrame viewId="test" title="Test view" panels={panels} />
    </SharedMapProvider>,
  );
  return { store, ...view };
}

describe("MapViewFrame overlays", () => {
  beforeEach(() => localStorage.clear());

  it("releases overlay insets on unmount for the next map route", () => {
    const { store, unmount } = renderFrame();
    expect(store.insets.bottom).toBeGreaterThan(0);
    unmount();
    expect(store.insets).toEqual({ top: 0, right: 0, bottom: 0, left: 0 });
  });

  it("declares one toggle per panel and opens only the default", () => {
    renderFrame();
    expect(screen.getByRole("heading", { level: 1, name: "Test view" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Records" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Filters" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("records body")).toBeVisible();
  });

  it("hides a closed panel from sight, focus and assistive technology", () => {
    const { container } = renderFrame();
    const closed = container.querySelector("#overlay-panel-filters");
    expect(closed).toHaveAttribute("hidden");
    expect(closed).toHaveAttribute("inert");
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    expect(closed).not.toHaveAttribute("hidden");
    expect(closed).not.toHaveAttribute("inert");
    expect(screen.getByRole("button", { name: "Filters" })).toHaveAttribute("aria-controls", "overlay-panel-filters");
  });

  it("shows one wide panel at a time", () => {
    const { container } = renderFrame();
    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(container.querySelector("#overlay-panel-details")).not.toHaveAttribute("hidden");
    expect(container.querySelector("#overlay-panel-records")).toHaveAttribute("hidden");
  });

  it("returns focus to the toggle when a panel is closed from inside", () => {
    renderFrame();
    fireEvent.click(screen.getByRole("button", { name: "Close Records" }));
    expect(screen.getByRole("button", { name: "Records" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Records" })).toHaveAttribute("aria-pressed", "false");
  });

  it("remembers which panels were open", () => {
    const first = renderFrame();
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    first.unmount();
    renderFrame();
    expect(screen.getByRole("button", { name: "Filters" })).toHaveAttribute("aria-pressed", "true");
  });

  it("has no detectable accessibility violations", async () => {
    const { container } = renderFrame();
    expect(await axe(container)).toHaveNoViolations();
  });
});
