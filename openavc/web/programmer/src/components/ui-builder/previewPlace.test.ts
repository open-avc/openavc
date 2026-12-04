// Where Preview shows a page: a sub-page in the container that shows it, the
// switches that put it there named outermost first.

import { describe, it, expect } from "vitest";
import { previewPlace } from "./previewPlace";
import type { MacroConfig, MasterElement, UIPage } from "../../api/types";

const page = (id: string, page_type?: string, elements: object[] = []): UIPage =>
  ({ id, name: id, page_type, elements, layouts: [] }) as unknown as UIPage;
const box = (id: string, default_page?: string) => ({ id, type: "subpage_container", default_page });
const switchTo = (container: string, target: string) => ({
  id: `go_${target}`, type: "button", bindings: { do: { press: [{ action: "ui.subpage", container, page: target }] } },
});

const pages = [
  page("main", "page", [box("area", "welcome"), switchTo("area", "lighting")]),
  page("dlg", "overlay", [box("dlg_area", "dlg_sub")]),
  page("welcome", "subpage"),
  page("lighting", "subpage", [box("inner", "presets")]),
  page("presets", "subpage"),
  page("dlg_sub", "subpage"),
  page("strip_sub", "subpage"),
  page("loose", "subpage"),
  page("loop_a", "subpage", [box("to_b", "loop_b")]),
  page("loop_b", "subpage", [box("to_a", "loop_a")]),
];
const masters = [{ ...box("strip", "strip_sub"), pages: ["main"] }] as unknown as MasterElement[];
const ui = { pages, master_elements: masters };
const at = (id: string, macros: MacroConfig[] = []) =>
  previewPlace(ui, macros, pages.find((p) => p.id === id) as UIPage);

describe("previewPlace", () => {
  it("previews a page, a dialog and a sidebar as themselves", () => {
    expect(at("main")).toEqual({ pageId: "main", shows: [] });
    expect(at("dlg")).toEqual({ pageId: "dlg", shows: [] });
  });

  it("previews a sub-page on the page holding a container that shows it, switched to it", () => {
    expect(at("welcome")).toEqual({ pageId: "main", shows: [["area", "welcome"]] });
    // Shown by a button's Show Sub-page action rather than as the default.
    expect(at("lighting")).toEqual({ pageId: "main", shows: [["area", "lighting"]] });
  });

  it("switches each container on the way when the container sits on another sub-page", () => {
    expect(at("presets")).toEqual({ pageId: "main", shows: [["area", "lighting"], ["inner", "presets"]] });
  });

  it("opens a dialog that holds the container, and a master's first page", () => {
    expect(at("dlg_sub")).toEqual({ pageId: "dlg", shows: [["dlg_area", "dlg_sub"]] });
    expect(at("strip_sub")).toEqual({ pageId: "main", shows: [["strip", "strip_sub"]] });
  });

  it("names a sub-page as itself when no container shows it, or only containers that come round", () => {
    expect(at("loose")).toEqual({ pageId: "loose", shows: [] });
    expect(at("loop_a")).toEqual({ pageId: "loop_a", shows: [] });
  });

  it("counts a macro's Show Sub-page step", () => {
    const macro = { id: "m", name: "M", steps: [{ action: "ui.subpage", container: "area", page: "loose" }] };
    expect(at("loose", [macro as unknown as MacroConfig])).toEqual({ pageId: "main", shows: [["area", "loose"]] });
  });
});
