import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fieldShown } from "./pluginFieldShown";

/**
 * The settings form hides a field whose `visible_when` its neighbours do not
 * meet, and the platform skips that field when it reads what a plugin's
 * settings name (`plugin_config.field_shown`). One case file holds both.
 */
type Case = { name: string; definition: unknown; values: Record<string, unknown>; shown: boolean };

// Read off disk: the case file lives outside this Vite project, and vitest
// runs with openavc/web/programmer as its cwd.
const { cases }: { cases: Case[] } = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/plugin_field_shown_cases.json"), "utf-8"),
);

describe("fieldShown", () => {
  it.each(cases.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    expect(fieldShown(c.definition, c.values)).toBe(c.shown);
  });
});
