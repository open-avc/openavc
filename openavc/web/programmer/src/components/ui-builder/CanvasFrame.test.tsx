import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { CanvasFrame } from "./CanvasFrame";

// The room the page takes at its zoom, and zooming out until all of it is in view.

const SCREEN = { width: 1000, height: 500 };
const builder = () => useUIBuilderStore.getState();

function Shown() {
  const zoom = useUIBuilderStore((s) => s.zoom);
  return <CanvasFrame box={SCREEN} zoom={zoom} isOverlay={false}><i data-testid="page" /></CanvasFrame>;
}

function inArea(width: number, height: number) {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(width);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(height);
}

beforeEach(() => useUIBuilderStore.setState({ zoom: 1, wholePageAsked: false }));
afterEach(() => vi.restoreAllMocks());

describe("the page's box", () => {
  it("takes the room the page has at the zoom it is drawn at", () => {
    useUIBuilderStore.setState({ zoom: 0.5 });
    render(<Shown />);
    const page = screen.getByTestId("page").parentElement!;
    expect(page).toHaveStyle({ width: "1000px", height: "500px", transform: "scale(0.5)" });
    expect(page.parentElement).toHaveStyle({ width: "500px", height: "250px" });
  });
});

describe("showing all of the page", () => {
  it.each([
    ["the width is what is short", [755, 900], 1, 0.75],
    ["the height is", [2000, 200], 1, 0.4],
    ["it fits as it is", [600, 900], 0.5, 0.5],
    ["there is hardly any room", [50, 900], 1, 0.25],
    ["the area has no size yet", [0, 0], 1, 1],
  ])("zooms out as far as it has to when %s", (_what, [width, height], before, after) => {
    inArea(width, height);
    useUIBuilderStore.setState({ zoom: before, wholePageAsked: true });
    render(<Shown />);
    expect(builder()).toMatchObject({ zoom: after, wholePageAsked: false });
  });

  it("leaves the zoom alone until it is asked", () => {
    inArea(500, 500);
    render(<Shown />);
    expect(builder().zoom).toBe(1);
    act(() => useUIBuilderStore.setState({ wholePageAsked: true }));
    expect(builder().zoom).toBe(0.5);
    act(() => builder().setZoom(1.5));
    expect(builder().zoom).toBe(1.5);
  });
});
