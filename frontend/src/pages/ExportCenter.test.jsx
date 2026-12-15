import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ExportCenter from "./ExportCenter";

const state = vi.hoisted(() => ({ exports: [] }));

vi.mock("@/lib/SkywatcherData", () => ({
  useSkywatcher: () => ({ loading: false, exports: state.exports }),
}));
vi.mock("@/components/skywatcher/drawers/DrawerHub", () => ({
  useDrawers: () => ({ open: { export: vi.fn() } }),
}));

const pkg = (id, fields) => ({
  id,
  package_id: id,
  package_name: `Package ${id}`,
  export_status: "valid",
  export_mode: "test",
  schema_valid: true,
  ...fields,
});

beforeEach(() => {
  state.exports = [];
});

it("says nothing about package eligibility when no packages are loaded", () => {
  render(<ExportCenter />);
  expect(screen.getByText(/No export packages are loaded\./)).toBeTruthy();
  expect(screen.queryByText(/All current packages are diagnostic/)).toBeNull();
});

it("calls every package diagnostic only when none is production eligible", () => {
  state.exports = [
    pkg("a", { production_eligible: false }),
    pkg("b", { production_eligible: true, export_mode: "production", contains_synthetic_rows: true }),
  ];
  render(<ExportCenter />);
  expect(screen.getByText(/All current packages are diagnostic/)).toBeTruthy();
});

it("counts eligible packages instead of claiming all are diagnostic", () => {
  state.exports = [
    pkg("a", { production_eligible: false }),
    pkg("b", { production_eligible: true, export_mode: "production", contains_synthetic_rows: false }),
  ];
  render(<ExportCenter />);
  expect(screen.getByText(/1 of 2 packages are production eligible\./)).toBeTruthy();
  expect(screen.queryByText(/All current packages are diagnostic/)).toBeNull();
});
