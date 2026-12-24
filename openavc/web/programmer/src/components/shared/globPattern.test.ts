import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { compileStatePattern } from "../plugins/pluginExtensionHelpers";
import { matchStateKeys } from "../plugins/routingMatrixHelpers";
import { globMatch } from "./globPattern";

// The platform's own cases (tests/test_pattern_index.py runs the same file),
// so a key the IDE lists under a pattern is one the platform hears.

interface GlobCase {
  pattern: string;
  name: string;
  matches: boolean;
}

const cases: GlobCase[] = JSON.parse(
  readFileSync(resolve(__dirname, "../../../../../../tests/fixtures/glob_pattern_cases.json"), "utf-8"),
).cases;

describe("a pattern is read as the platform reads it", () => {
  it.each(cases)("$pattern against $name", ({ pattern, name, matches }) => {
    expect(globMatch(pattern, name)).toBe(matches);
  });

  it.each(cases.filter((c) => c.pattern.trim() !== ""))(
    "$pattern against $name, on a plugin's status card",
    ({ pattern, name, matches }) => {
      expect(compileStatePattern(pattern)!.test(name)).toBe(matches);
    },
  );

  it("names a routing matrix's rows by what the * stood for, beside the other wildcards", () => {
    const keys = ["plugin.x.a1.tx.7", "plugin.x.b1.tx.8", "plugin.x.c1.tx.9", "plugin.x.a12.tx.1"];
    expect(matchStateKeys(keys, "plugin.x.[ab]?.tx.*").map((m) => m.name)).toEqual(["7", "8"]);
  });
});
