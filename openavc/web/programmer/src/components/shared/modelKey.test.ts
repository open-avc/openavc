// The model rule's corpus, the one `tests/test_model_key.py` runs against the
// server's copy: two spellings, the first one's key, and whether they name one
// model.

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { modelKey, sameModel } from "./modelKey";

type Case = { name: string; a: string; b: string; key: string; same: boolean };

// Read off disk rather than imported: the corpus lives outside this Vite
// project, and vitest runs with openavc/web/programmer as the cwd.
const cases: Case[] = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/model_key_cases.json"), "utf-8"),
).cases;

describe("model rule corpus", () => {
  it("has cases", () => {
    expect(cases.length).toBeGreaterThan(10);
  });

  it.each(cases)("$name", ({ a, b, key, same }) => {
    expect(modelKey(a)).toBe(key);
    expect(sameModel(a, b)).toBe(same);
    expect(sameModel(b, a)).toBe(same);
  });
});
