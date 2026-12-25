import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import Readiness from "./Readiness";

const state = vi.hoisted(() => ({ observations: [] }));

vi.mock("@/lib/SkywatcherData", () => ({
  useSkywatcher: () => ({ loading: false, observations: state.observations, readiness: [] }),
}));

beforeEach(() => {
  state.observations = [];
});

it("reports live observations as missing only when every loaded observation is synthetic", () => {
  state.observations = [{ id: "a", synthetic_flag: true }];
  render(<Readiness />);
  expect(screen.getByText("No non-synthetic observations loaded. Dataset is synthetic/diagnostic only.")).toBeTruthy();
  expect(screen.getByText("Missing")).toBeTruthy();
});

it("counts non-synthetic observations instead of calling them missing", () => {
  state.observations = [{ id: "a", synthetic_flag: true }, { id: "b", synthetic_flag: false }];
  render(<Readiness />);
  expect(screen.getByText("1 non-synthetic observation loaded.")).toBeTruthy();
  expect(screen.queryByText("Missing")).toBeNull();
});

it("uses level-two section headings directly below the page title", () => {
  render(<Readiness />);
  expect(screen.getByRole("heading", { name: "Readiness / Blockers", level: 1 })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Active Blockers & Warnings", level: 2 })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Recommended Next Actions", level: 2 })).toBeTruthy();
  expect(screen.queryAllByRole("heading", { level: 3 })).toHaveLength(0);
});
