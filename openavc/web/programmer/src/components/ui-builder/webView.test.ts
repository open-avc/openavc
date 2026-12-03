// From Left's limit, over the cases tests/test_web_frame.py runs against the
// panel's own sum (openavc/web/panel/modules/web.js).

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { furthestLeft } from "./webView";

type Case = { page_width: number; zoom: number; furthest_left: number };

// Read off disk rather than imported: the cases live outside this Vite
// project, and vitest runs with openavc/web/programmer as the cwd.
const { cases }: { cases: Case[] } = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/web_view_cases.json"), "utf-8"),
);

describe("how far From Left goes", () => {
  it.each(cases)("a page $page_width wide at $zoom% goes to $furthest_left", ({ page_width, zoom, furthest_left }) => {
    expect(furthestLeft(page_width, zoom)).toBeCloseTo(furthest_left, 6);
  });
});
