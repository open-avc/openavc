import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import ToastContainer from "./ToastContainer";
import { useToastStore } from "../../store/toastStore";

beforeEach(() => {
  useToastStore.setState({ toasts: [] });
});

describe("ToastContainer", () => {
  it("draws a toast's action as a button that runs it", () => {
    const run = vi.fn();
    render(<ToastContainer />);
    act(() => {
      useToastStore.getState().addToast("OpenAVC is now version 0.43.0.", "info", 0, { label: "Reload", run });
    });
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("draws no action button on a toast without one", () => {
    render(<ToastContainer />);
    act(() => {
      useToastStore.getState().addToast("Saved", "success", 0);
    });
    expect(screen.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual(["Dismiss"]);
  });
});
