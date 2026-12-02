// Which Sub-page Containers show which sub-pages, and how a sub-page comes to
// be drawn around a container. The corpus is the one `tests/test_subpage_shows.py`
// runs against the server's reading, so the page review's sizes and the checks
// for a sub-page shown inside itself start from one answer on both sides.

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { subpageShows, type ShowsSource } from "./subpageShows";
import type { MacroConfig } from "../../api/types";

interface Case {
  name: string;
  ui: ShowsSource;
  macros: MacroConfig[];
  containers: string[];
  shown_in: Record<string, string[]>;
  page_of: Record<string, string | null>;
  around: { container: string; page: string; chain: [string, string][] | null }[];
}

// Read off disk rather than imported: the corpus lives outside this Vite
// project, and vitest runs with openavc/web/programmer as the cwd.
const corpus: Case[] = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/subpage_shows_cases.json"), "utf-8"),
);

describe("subpageShows: the corpus the server answers too", () => {
  it("has a chain of each length, a container inside nothing, and a sub-page two containers show", () => {
    const chains = corpus.flatMap((c) => c.around.map((asked) => asked.chain));
    expect(chains).toContain(null);
    expect(new Set(chains.flatMap((chain) => (chain === null ? [] : [chain.length])))).toEqual(new Set([0, 1, 2, 3]));
    expect(corpus.some((c) => Object.values(c.shown_in).some((boxes) => boxes.length > 1))).toBe(true);
  });

  it.each(corpus.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const shows = subpageShows(c.ui, c.macros);
    expect([...shows.containers.keys()].sort()).toEqual(c.containers);
    for (const [page, boxes] of Object.entries(c.shown_in)) expect(shows.shownIn(page)).toEqual(boxes);
    for (const [box, page] of Object.entries(c.page_of)) expect(shows.pageOf(box)?.id ?? null).toBe(page);
    for (const asked of c.around) {
      expect(shows.chainAround(asked.container, asked.page), `${asked.container} in ${asked.page}`).toEqual(asked.chain);
    }
  });
});

describe("subpageShows: what a project that is not all there says", () => {
  it("reads no project, and one with no pages or macros, as showing nothing", () => {
    for (const shows of [subpageShows(null), subpageShows(undefined, null), subpageShows({}, undefined)]) {
      expect(shows.containers.size).toBe(0);
      expect(shows.shownIn("a")).toEqual([]);
      expect(shows.pageOf("box")).toBeNull();
      expect(shows.chainAround("box", "a")).toBeNull();
    }
  });

  it("answers an id that is no text with nothing", () => {
    const shows = subpageShows(corpus[1].ui, corpus[1].macros);
    expect(shows.shownIn(undefined)).toEqual([]);
    expect(shows.pageOf(7)).toBeNull();
    expect(shows.chainAround(null, "a")).toBeNull();
    expect(shows.chainAround("self_box", undefined)).toBeNull();
  });
});
