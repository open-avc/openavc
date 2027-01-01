import { describe, expect, it, vi } from "vitest";
import { renderHook } from "@testing-library/react";
import type { ProjectConfig, UIPage } from "../../api/types";
import { usePanelEdits } from "./panelEdits";
import type { ProjectEdit } from "./useEditRun";

// A page may have a theme of its own, and the project's settings over a theme
// are for the project's theme alone.

const SETTINGS = { theme: "dark", theme_id: "house", accent_color: "#e91e63", font_family: "", theme_overrides: {} };

const page = (id: string, theme_id?: string) =>
  ({ id, name: id, theme_id, elements: [{ id: `${id}_b`, type: "button", style: { bg_color: "#101010", font_size: 2 } }] }) as unknown as UIPage;

const PROJECT = { ui: { settings: SETTINGS, pages: [page("main"), page("amp", "brand")] } } as unknown as ProjectConfig;

function done(act: (edits: ReturnType<typeof usePanelEdits>) => void, id = "house", project = PROJECT) {
  const run = { commit: vi.fn<(e: ProjectEdit) => void>(), join: vi.fn<(e: ProjectEdit) => void>() };
  const { result } = renderHook(() => usePanelEdits(project, run, { themes: [], id, defaults: { button: { bg_color: "#222222" } } }));
  act(result.current);
  expect(run.commit).toHaveBeenCalledTimes(1);
  return run.commit.mock.calls[0][0].patch.ui!;
}

const themes = (ui: { pages?: UIPage[] }) => ui.pages?.map((p) => p.theme_id ?? "");

describe("the edits of a page's own theme", () => {
  it("gives one page a theme and changes nothing else", () => {
    const ui = done((e) => e.choosePageTheme("main", "slate"));
    expect(themes(ui)).toEqual(["slate", "brand"]);
    expect(ui.settings).toEqual(SETTINGS);
  });

  it("leaves a page's theme, the project's settings as they were", () => {
    const ui = done((e) => e.leaveTheme("brand"));
    expect(themes(ui)).toEqual(["", ""]);
    expect(ui.settings).toEqual(SETTINGS);
  });

  it("leaves the project's theme, a page with another of its own keeping it", () => {
    const ui = done((e) => e.leaveTheme("house"));
    expect(ui.settings).toMatchObject({ theme_id: "dark-default", accent_color: "" });
    expect(themes(ui)).toEqual(["", "brand"]);
  });

  it.each([["house", [{ font_size: 2 }, { bg_color: "#101010", font_size: 2 }]], ["brand", [{ bg_color: "#101010", font_size: 2 }, { font_size: 2 }]]])(
    "puts the styles back on the pages drawn in %s",
    (id, styles) => {
      const ui = done((e) => e.resetStyles(), id);
      expect(ui.pages.map((p) => p.elements[0].style)).toEqual(styles);
    },
  );
});
