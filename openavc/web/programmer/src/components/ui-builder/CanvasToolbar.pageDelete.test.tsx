import { describe, it, expect, beforeEach, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A page delete in the Builder's toolbar takes the page's controls with it,
// and says what still names one of them, as deleting the control does: the
// real toolbar over the real stores (test/uiBuilderHarness), whose project has
// a macro and a variable that name btn_1 on page "main".

const toasts = vi.hoisted(() => ({ lasting: vi.fn() }));
vi.mock("../../store/toastStore", async (original) => ({
  ...(await original<typeof import("../../store/toastStore")>()),
  showLastingWarning: toasts.lasting,
}));

import { CanvasToolbar } from "./CanvasToolbar";
import { useProjectStore } from "../../store/projectStore";
import { makeProject, resetMocks, seed } from "../../test/uiBuilderHarness";

beforeEach(() => {
  resetMocks();
  toasts.lasting.mockReset();
  seed(makeProject(), { selectedPageId: "main" });
});

function deletePage(title: string) {
  render(<CanvasToolbar pages={useProjectStore.getState().project!.ui.pages} selectedPageId="main" />);
  fireEvent.mouseEnter(screen.getByTitle(new RegExp(`^${title}: `)));
  fireEvent.click(screen.getByTitle("Delete page"), { detail: 1 });
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
}

describe("deleting a page", () => {
  it("says what still names the controls it took", () => {
    deletePage("Main");
    expect(useProjectStore.getState().project!.ui.pages.map((p) => p.id)).toEqual(["other"]);
    expect(toasts.lasting).toHaveBeenCalledWith(
      '"btn_1" is still named by macro "M1" and variable "v1". Update or remove them, or undo the delete.',
    );
  });

  it("says nothing when nothing names them", () => {
    deletePage("Other");
    expect(useProjectStore.getState().project!.ui.pages.map((p) => p.id)).toEqual(["main"]);
    expect(toasts.lasting).not.toHaveBeenCalled();
  });
});
