import { describe, it, expect, beforeEach } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";

// A view that holds unsaved work it cannot keep: every way of leaving it
// waits for an answer, and the answer either leaves or stays.

import { useNavigationStore } from "../../store/navigationStore";
import { LeaveUnsavedDialog } from "./LeaveUnsavedDialog";

const PAGE = "plugin-view:acme_widget.designer" as const;

beforeEach(() => {
  window.history.replaceState(null, "", `#${PAGE}`);
  useNavigationStore.setState({ activeView: PAGE, pendingFocus: null, unsaved: null, pendingLeave: null });
});

function unsaved() {
  act(() => useNavigationStore.getState().setUnsaved("Widget Designer"));
}

describe("leaving a view with unsaved work", () => {
  it("is not asked about while nothing is unsaved", () => {
    render(<LeaveUnsavedDialog />);
    act(() => useNavigationStore.getState().navigateTo("devices"));
    expect(useNavigationStore.getState().activeView).toBe("devices");
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("asks, and Stay keeps the view and its work", () => {
    render(<LeaveUnsavedDialog />);
    unsaved();
    act(() => useNavigationStore.getState().navigateTo("devices"));

    expect(screen.getByText("Leave Widget Designer?")).toBeInTheDocument();
    expect(screen.getByText("Widget Designer has unsaved changes. Leaving discards them.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Stay" }));

    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(useNavigationStore.getState().activeView).toBe(PAGE);
    expect(useNavigationStore.getState().unsaved).toBe("Widget Designer");
  });

  it("asks, and Discard & Leave goes where it was going, with its focus", () => {
    render(<LeaveUnsavedDialog />);
    unsaved();
    act(() => useNavigationStore.getState().navigateTo("macros", { type: "macro", id: "system_on" }));
    fireEvent.click(screen.getByRole("button", { name: "Discard & Leave" }));

    expect(useNavigationStore.getState().activeView).toBe("macros");
    expect(useNavigationStore.getState().pendingFocus).toEqual({ type: "macro", id: "system_on" });
    expect(useNavigationStore.getState().unsaved).toBeNull();
    expect(window.location.hash).toBe("#macros");
  });

  it("asks when the address changes, and puts the address back meanwhile", () => {
    render(<LeaveUnsavedDialog />);
    unsaved();
    act(() => {
      window.history.pushState(null, "", "#devices");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });

    expect(useNavigationStore.getState().activeView).toBe(PAGE);
    expect(window.location.hash).toBe(`#${PAGE}`);
    expect(screen.getByText("Leave Widget Designer?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Discard & Leave" }));
    expect(useNavigationStore.getState().activeView).toBe("devices");
  });

  it("does not ask about a move to the view already open", () => {
    render(<LeaveUnsavedDialog />);
    unsaved();
    act(() => useNavigationStore.getState().navigateTo(PAGE));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});
