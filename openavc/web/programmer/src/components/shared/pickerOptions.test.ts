import { describe, expect, it } from "vitest";
import { PAGE_RULES } from "../../api/projectValues.gen";
import { getStepType } from "../macros/macroHelpers";
import { NAVIGATE_SPECIAL_GROUP, pageGroups, subpageContainerGroups, subpageOptions } from "./pickerOptions";

const ids = (groups: ReturnType<typeof pageGroups>) =>
  groups.map((g) => [g.label, g.options.map((o) => o.value)]);

describe("pageGroups", () => {
  it("lists regular pages first, then overlays and sidebars", () => {
    const pages = [
      { id: "dlg", page_type: "overlay" },
      { id: "home", page_type: "page" },
      { id: "side", page_type: "sidebar" },
      { id: "fresh" },
    ];
    expect(ids(pageGroups(pages))).toEqual([
      ["Pages", ["home", "fresh"]],
      ["Overlays / Sidebars", ["dlg", "side"]],
    ]);
  });

  it("lists a page of a type the panel does not know with the pages, as it draws", () => {
    const pages = [{ id: "home" }, { id: "confirm", page_type: "modal" }, { id: "dlg", page_type: "overlay" }];
    expect(ids(pageGroups(pages))).toEqual([
      ["Pages", ["home", "confirm"]],
      ["Overlays / Sidebars", ["dlg"]],
    ]);
  });

  it("leaves a sub-page out, since no page move lands on one", () => {
    const pages = [{ id: "home" }, { id: "media_sub", page_type: "subpage" }, { id: "dlg", page_type: "overlay" }];
    expect(ids(pageGroups(pages))).toEqual([["Pages", ["home"]], ["Overlays / Sidebars", ["dlg"]]]);
    expect(pageGroups([{ id: "media_sub", page_type: "subpage" }])).toEqual([]);
  });

  it("leaves out a group with nothing in it", () => {
    expect(ids(pageGroups([{ id: "dlg", page_type: "overlay" }]))).toEqual([["Overlays / Sidebars", ["dlg"]]]);
    expect(pageGroups([])).toEqual([]);
  });
});

describe("the panel's own moves", () => {
  const moves = Object.values(PAGE_RULES.navigation_words);

  it("are offered by the move picker, each once, as the page rules spell them", () => {
    expect(NAVIGATE_SPECIAL_GROUP.options.map((o) => o.value)).toEqual(moves);
  });

  it("each read as a move of their own in a Navigate Panel step, never a page", () => {
    const summary = getStepType("ui.navigate")!.summary!;
    const said = moves.map((page) => summary({ action: "ui.navigate", page }, [], []));
    expect(said).toEqual(["Back", "Dismiss overlay"]);
    expect(summary({ action: "ui.navigate", page: "home" }, [], [])).toBe("Go to home");
  });
});

describe("the sub-page pickers", () => {
  const box = (id: string) => ({ id, type: "subpage_container" });

  it("offer sub-pages only, by name with the id beside it", () => {
    const pages = [
      { id: "home", name: "Home" },
      { id: "media_sub", name: "Media", page_type: "subpage" },
      { id: "dlg", page_type: "overlay" },
      { id: "cam_sub", page_type: "subpage" },
    ];
    expect(subpageOptions(pages)).toEqual([
      { value: "media_sub", label: "Media", hint: "media_sub" },
      { value: "cam_sub", label: "cam_sub", hint: "cam_sub" },
    ]);
    expect(subpageOptions([{ id: "home" }])).toEqual([]);
  });

  it("list the containers under the page each is on, then the masters', with no group for a page that has none", () => {
    const pages = [
      { id: "home", name: "Home", elements: [box("source_box"), { id: "b", type: "button" }, box("tab_box")] },
      { id: "plain", name: "Plain", elements: [{ id: "g", type: "group" }] },
      { id: "bare" },
      { id: "media_sub", page_type: "subpage", elements: [box("inner_box")] },
    ];
    expect(subpageContainerGroups(pages, [box("status_box"), { id: "logo", type: "image" }])).toEqual([
      { label: "Home", options: [{ value: "source_box", label: "source_box" }, { value: "tab_box", label: "tab_box" }] },
      { label: "media_sub", options: [{ value: "inner_box", label: "inner_box" }] },
      { label: "Master Elements", options: [{ value: "status_box", label: "status_box" }] },
    ]);
    expect(subpageContainerGroups(pages).map((g) => g.label)).toEqual(["Home", "media_sub"]);
    expect(subpageContainerGroups([], [{ id: "logo", type: "image" }])).toEqual([]);
  });

  it("are what a Show Sub-page step is read by: its sub-page, then its container", () => {
    const summary = getStepType("ui.subpage")!.summary!;
    expect(summary({ action: "ui.subpage", container: "source_box", page: "media_sub" }, [], [])).toBe("Show media_sub in source_box");
    expect(summary({ action: "ui.subpage", container: "", page: "" }, [], [])).toBe("Show ? in ?");
  });
});
