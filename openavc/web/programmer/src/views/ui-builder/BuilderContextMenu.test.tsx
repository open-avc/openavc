import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// Make Master Element on the canvas's right-click menu: offered on a regular
// page, and on an overlay, a sidebar or a sub-page shown and not offered,
// since a master is drawn on regular pages alone.

import { BuilderContextMenu, MASTER_ON_REGULAR_PAGES_ONLY } from "./BuilderContextMenu";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import type { UIPage } from "../../api/types";

const page = (page_type?: string): UIPage => ({ id: "p", name: "P", page_type, elements: [], layouts: [] }) as unknown as UIPage;

const edits = () => ({
  remove: vi.fn(), duplicate: vi.fn(), copy: vi.fn(), paste: vi.fn(), bringToFront: vi.fn(),
  sendToBack: vi.fn(), promote: vi.fn(), demote: vi.fn(), deleteMaster: vi.fn(),
});

beforeEach(() => {
  useUIBuilderStore.setState({ selectedElementIds: [], contextMenu: { x: 10, y: 10, elementId: "btn" } });
});

const item = () => screen.getByRole("button", { name: /Make Master Element/ });

describe("Make Master Element", () => {
  it("is offered on a regular page and promotes the control clicked", () => {
    const e = edits();
    render(<BuilderContextMenu edits={e} page={page()} />);
    expect(item()).toBeEnabled();
    expect(item().parentElement).not.toHaveAttribute("title");
    fireEvent.click(item());
    expect(e.promote).toHaveBeenCalledWith("btn");
    expect(useUIBuilderStore.getState().contextMenu).toBeNull();
  });

  it.each(["overlay", "sidebar", "subpage"])("is shown and not offered on a %s, saying why", (type) => {
    const e = edits();
    render(<BuilderContextMenu edits={e} page={page(type)} />);
    expect(item()).toBeDisabled();
    expect(item().parentElement).toHaveAttribute("title", MASTER_ON_REGULAR_PAGES_ONLY);
    fireEvent.click(item());
    expect(e.promote).not.toHaveBeenCalled();
  });
});
