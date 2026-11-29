import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { CHILD_RESERVED_PROPS } from "../../api/types";
import { childVariables } from "./childVariables";

// The platform's case table (tests/test_child_variables.py runs it against
// drivers/declared_names.py child_variables). Read off disk: the corpus lives
// outside this Vite project, and vitest runs with openavc/web/programmer as
// its cwd.
type Case = {
  name: string;
  type_def: unknown;
  names: string[];
  variables: Record<string, Record<string, unknown>>;
};
const corpusPath = resolve(process.cwd(), "../../../tests/fixtures/child_variables_cases.json");
const cases: Case[] = JSON.parse(readFileSync(corpusPath, "utf-8")).cases;

describe("a child type's variables, as the platform reads them", () => {
  it("has cases, each carrying every property every child has", () => {
    expect(cases.length).toBeGreaterThan(3);
    for (const c of cases) {
      for (const prop of CHILD_RESERVED_PROPS) expect(c.names).toContain(prop);
    }
  });

  for (const c of cases) {
    it(c.name, () => {
      const variables = childVariables(c.type_def);
      expect(Object.keys(variables)).toEqual(c.names);
      expect(variables).toEqual(c.variables);
    });
  }

  it("hands back a copy, so a reader that edits it edits no other's", () => {
    childVariables(null).online.type = "string";
    expect(childVariables(null).online.type).toBe("boolean");
  });
});
