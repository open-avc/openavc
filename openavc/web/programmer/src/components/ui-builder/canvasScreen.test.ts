import { describe, it, expect } from "vitest";
import type { UIPage } from "../../api/types";
import { PAGE_RULES } from "../../api/projectValues.gen";
import { canvasBox } from "./canvasScreen";

const SCREEN = { width: 1000, height: 600 };

function page(page_type: string, overlay?: { width?: number; height?: number }): UIPage {
  return { id: "p", name: "P", page_type, overlay, elements: [], layouts: [] } as unknown as UIPage;
}

describe("the size the canvas draws a page at", () => {
  it("is the whole screen for a page, and for anything in Preview", () => {
    expect(canvasBox(page("page"), false, SCREEN)).toEqual(SCREEN);
    expect(canvasBox(page("overlay", { width: 50, height: 40 }), true, SCREEN)).toEqual(SCREEN);
  });

  it("is a dialog's own box while it is designed, and the default for one with none", () => {
    expect(canvasBox(page("overlay", { width: 50, height: 40 }), false, SCREEN)).toEqual({ width: 500, height: 240 });
    const { width, height } = PAGE_RULES.overlay_box.overlay;
    expect(canvasBox(page("overlay"), false, SCREEN)).toEqual({ width: Math.round(width * 10), height: Math.round(height * 6) });
  });

  it("is a sidebar's width and the screen's full height", () => {
    expect(canvasBox(page("sidebar", { width: 25, height: 40 }), false, SCREEN)).toEqual({ width: 250, height: 600 });
    expect(canvasBox(page("sidebar"), false, SCREEN).width).toBe(Math.round(PAGE_RULES.overlay_box.sidebar.width * 10));
  });
});
