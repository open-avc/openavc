import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { PAGE_RULES } from "../../api/projectValues.gen";
import { PAGE_TYPE_LABELS, isDestination, isRegularPage, isSubpage, opensOver, pageTypeOf } from "./pageType";

type Case = { page: { id: string; page_type?: unknown }; reads_as: string };

// tests/test_page_rules_mirror.py holds the page rules to the same cases.
const CASES = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/page_type_cases.json"), "utf-8"),
) as Case[];

describe("a page's type", () => {
  it("reads as the page rules read it", () => {
    for (const { page, reads_as } of CASES) {
      expect(pageTypeOf(page), JSON.stringify(page)).toBe(reads_as);
    }
  });

  it("opens over the page on screen only as an overlay or a sidebar", () => {
    for (const { page, reads_as } of CASES) {
      const over = reads_as === "overlay" || reads_as === "sidebar";
      expect(opensOver(page), JSON.stringify(page)).toBe(over);
    }
  });

  it("is a sub-page, which no page move lands on, only as a sub-page", () => {
    for (const { page, reads_as } of CASES) {
      const sub = reads_as === "subpage";
      expect(isSubpage(page), JSON.stringify(page)).toBe(sub);
      expect(isDestination(page), JSON.stringify(page)).toBe(!sub);
    }
  });

  it("is a regular page only when it reads as one", () => {
    for (const { page, reads_as } of CASES) {
      expect(isRegularPage(page), JSON.stringify(page)).toBe(reads_as === "page");
    }
  });

  it("covers every reading", () => {
    expect(new Set(CASES.map((c) => c.reads_as))).toEqual(new Set(PAGE_RULES.page_types));
  });

  it("has a name in the Builder for each type, in the page rules' order", () => {
    expect(Object.keys(PAGE_TYPE_LABELS)).toEqual([...PAGE_RULES.page_types]);
    expect(Object.values(PAGE_TYPE_LABELS)).toEqual(["Page", "Overlay", "Sidebar", "Sub-page"]);
  });
});
