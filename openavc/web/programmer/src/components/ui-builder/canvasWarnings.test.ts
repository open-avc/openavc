// The canvas's warning badges measure with the theme the canvas draws: a
// slider's thumb, and the border a theme gives every Sub-page Container.
import { describe, expect, it } from "vitest";
import { renderHook } from "@testing-library/react";
import type { ProjectConfig, UIPage } from "../../api/types";
import { useCollectionsStore } from "../../store/collectionsStore";
import { added, leftToDo } from "../../test/collectionFixtures";
import { useCanvasWarnings } from "./canvasWarnings";
import type { ThemeDefaults } from "./themeReferences";

const page = (id: string, page_type: string, element: Record<string, unknown>, box: number[]): UIPage => ({
  id, name: id, page_type, elements: [element],
  layouts: [{
    id: "landscape", orientation: "landscape", primary: true, hidden: [],
    placements: { [element.id as string]: { x: box[0], y: box[1], w: box[2], h: box[3] } },
  }],
}) as unknown as UIPage;

/** 640x112px: room for a slider with the panel's own 44px thumb, not with a 70px one. */
const main = page("main", "page", { id: "level", type: "slider", bindings: {} }, [0, 0, 50, 14]);
/** Shown in a 200x100px container, where a third of the height is 33px. */
const holder = page("holder", "page", { id: "box", type: "subpage_container", default_page: "sub" }, [0, 0, 15.625, 12.5]);
const sub = page("sub", "subpage", { id: "go", type: "button", label: "Go", bindings: {} }, [0, 0, 50, 50]);
const project = { ui: { pages: [main, holder, sub], master_elements: [], settings: {} }, macros: [] } as unknown as ProjectConfig;

const badge = (of: UIPage, id: string, themeDefaults?: ThemeDefaults) =>
  renderHook(() => useCanvasWarnings(of, null, { previewMode: false, masters: [], project, themeDefaults: themeDefaults && (() => themeDefaults) }))
    .result.current.get(id);

describe("the canvas's warning badges", () => {
  it("measures a slider with the theme's thumb", () => {
    expect(badge(main, "level")).toBeUndefined();
    expect(badge(main, "level", { slider: { thumb_size: 5 } })).toContain("slider thumb is 70px");
  });

  it("measures a sub-page inside the border the theme gives every container", () => {
    expect(badge(sub, "go")).toContain("Measured at 200x100px");
    expect(badge(sub, "go", { subpage_container: { border_width: 1 } })).toContain("Measured at 172x72px");
  });

  it("says what a collection left to do on a control first, and what it draws wrong after", () => {
    useCollectionsStore.setState({ added: [added({ problems: [leftToDo("Level"), leftToDo("Mute")] })] });
    expect(badge(main, "mute")).toBe("Left to do:\nMute is not set yet.");
    expect(badge(main, "level", { slider: { thumb_size: 5 } })).toMatch(/^Left to do:\nLevel is not set yet\.\n\n.*slider thumb is 70px/s);
    const { result } = renderHook(() => useCanvasWarnings(main, null, { previewMode: true, masters: [], project, themeDefaults: undefined }));
    expect(result.current.size).toBe(0);
    useCollectionsStore.setState({ added: [] });
  });
});
