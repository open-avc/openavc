import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook } from "@testing-library/react";
import type { DragEndEvent, DragStartEvent } from "@dnd-kit/core";
import type { CollectionSummary } from "../../api/collectionsClient";
import type { UIPage } from "../../api/types";
import { summary } from "../../test/collectionFixtures";
import { el, page } from "../../test/uiBuilderHarness";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { usePaletteDrop } from "./usePaletteDrop";

// A collection dragged onto the page from its tab: the footprint is the size
// its controls take there, kept whole on the page, and it is dropped exactly
// where that showed.

const GRID = { left: 100, top: 50, width: 1000, height: 500 };
const HOME = page("home", [el("box", "group")], { box: { x: 50, y: 50, w: 45, h: 40 } }, { snap: { enabled: false, x: 5, y: 5 } });
const footprint = () => useUIBuilderStore.getState().paletteDragPreview;

function canvas() {
  const grid = document.createElement("div");
  grid.setAttribute("data-canvas-grid", "");
  grid.getBoundingClientRect = () => ({ ...GRID, x: 100, y: 50, right: 1100, bottom: 550, toJSON: () => ({}) }) as DOMRect;
  document.body.appendChild(grid);
}

/** Percent of the page, as a place on the screen. */
const at = (x: number, y: number) => ({ clientX: GRID.left + x * 10, clientY: GRID.top + y * 5 });

function dragging(collection: CollectionSummary, over: UIPage = HOME, layoutId: string | null = null) {
  const onAdd = vi.fn();
  const onAddCollection = vi.fn();
  const { result } = renderHook(() => usePaletteDrop({ page: over, layoutId, panelElements: undefined, onAdd, onAddCollection }));
  const active = { data: { current: { source: "collection", collection } } };
  const activatorEvent = { clientX: 20, clientY: 20, target: document.createElement("div") };
  act(() => result.current.dndProps.onDragStart({ active, activatorEvent } as unknown as DragStartEvent));
  return {
    result,
    onAdd,
    onAddCollection,
    move: (x: number, y: number) => act(() => { window.dispatchEvent(new MouseEvent("pointermove", at(x, y))); }),
    drop: (onCanvas = true) => act(() => {
      result.current.dndProps.onDragEnd({ active, activatorEvent, over: onCanvas ? { id: "canvas-drop" } : null } as unknown as DragEndEvent);
    }),
  };
}

beforeEach(canvas);
afterEach(() => { document.body.innerHTML = ""; });

describe("a collection dragged onto the page", () => {
  it("lands where its footprint showed, at the size its controls take", () => {
    const drag = dragging(summary());
    drag.move(30, 40);
    expect(footprint()).toMatchObject({ placement: { x: 10, y: 15, w: 40, h: 50 }, label: "Zone audio", adoptInto: null });
    drag.drop();
    expect(drag.onAddCollection).toHaveBeenCalledExactlyOnceWith(summary(), { page: "home", x: 10, y: 15, container: "" });
    expect(drag.onAdd).not.toHaveBeenCalled();
    expect(footprint()).toBeNull();
  });

  it("says which arrangement of the page it was dropped in", () => {
    const drag = dragging(summary(), HOME, "tall");
    drag.move(30, 40);
    drag.drop();
    expect(drag.onAddCollection.mock.calls[0][1]).toMatchObject({ page: "home", layout: "tall" });
  });

  it("is kept whole on the page when dropped near its edge", () => {
    const drag = dragging(summary());
    drag.move(1, 99);
    expect(footprint()!.placement).toEqual({ x: 0, y: 50, w: 40, h: 50 });
  });

  it("goes in a container that holds all of it, and on the page over a smaller one", () => {
    const small = dragging(summary({ spans: { landscape: { x: 0, y: 0, w: 20, h: 20 } } }));
    small.move(70, 70);
    expect(footprint()!.adoptInto).toBe("box");
    small.drop();
    expect(small.onAddCollection.mock.calls[0][1]).toMatchObject({ x: 60, y: 60, container: "box" });

    const large = dragging(summary());
    large.move(70, 70);
    expect(footprint()!.adoptInto).toBeNull();
  });

  it("is the size it was saved at for the way round on screen", () => {
    const drag = dragging(summary(), HOME, "home_port");
    drag.move(50, 40);
    expect(footprint()!.placement).toEqual({ x: 20, y: 25, w: 60, h: 30 });
  });

  it("covers more of a dialog, which is part of the screen", () => {
    const dialog = { ...HOME, page_type: "overlay", overlay: { width: 50, height: 50 }, elements: [] } as unknown as UIPage;
    const drag = dragging(summary({ spans: { landscape: { x: 0, y: 0, w: 20, h: 40 } } }), dialog);
    drag.move(50, 50);
    expect(footprint()!.placement).toEqual({ x: 30, y: 10, w: 40, h: 80 });
  });

  it("with nothing to place is dropped anywhere on the page, with no footprint", () => {
    const macro = summary({ spans: {} });
    const drag = dragging(macro);
    drag.move(50, 50);
    expect(footprint()).toBeNull();
    expect(drag.result.current.ghost).toMatchObject({ label: "Zone audio" });
    drag.drop();
    expect(drag.onAddCollection).toHaveBeenCalledExactlyOnceWith(macro, { page: "home", x: undefined, y: undefined, container: "" });
  });

  it("adds nothing when it is let go off the page", () => {
    const drag = dragging(summary());
    drag.move(50, 50);
    drag.drop(false);
    expect(drag.onAddCollection).not.toHaveBeenCalled();
  });
});
