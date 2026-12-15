import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { Toaster } from "./toaster";
import { toast } from "./use-toast";

it("closes a toast when its named close button is pressed", () => {
  const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
  render(<Toaster />);
  act(() => {
    toast({ title: "Notes saved" });
  });
  expect(screen.getByText("Notes saved")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Close notification" }));

  expect(screen.queryByText("Notes saved")).toBeNull();
  // open/onOpenChange must not reach the DOM as unknown attributes.
  expect(consoleError).not.toHaveBeenCalled();
  consoleError.mockRestore();
});
