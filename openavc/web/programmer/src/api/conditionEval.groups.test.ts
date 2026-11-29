import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { conditionGroups } from "./conditionEval";

// The groups a macro or trigger condition carries, which it cannot check,
// read as the server's condition_groups reads them, over the case file both
// sides run.

interface GroupsCase {
  name: string;
  condition: Record<string, unknown>;
  groups: string[];
}

const CASES: GroupsCase[] = JSON.parse(readFileSync(
  resolve(process.cwd(), "../../../tests/fixtures/condition_groups_cases.json"), "utf-8",
)).cases;

describe("conditionGroups", () => {
  it.each(CASES.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    expect(conditionGroups(c.condition)).toEqual(c.groups);
  });
});
