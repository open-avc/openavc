import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { DriverParamDef } from "../../api/types";
import { hasMissingRequired } from "../../views/devices/actionParamFields";
import { coerceCommandParams, commandParamsBlocked } from "./commandParams";
import { hasInvalidParams, validateParam } from "./paramValidation";

// The platform's case table (tests/test_param_value_cases.py runs it against
// drivers/param_validation.py). Read off disk: the corpus lives outside this
// Vite project, and vitest runs with openavc/web/programmer as its cwd.
type Case = {
  name: string;
  param: Partial<DriverParamDef>;
  typed: string;
  refused?: boolean;
  posts?: Record<string, unknown>;
  form_holds?: string;
};
const corpusPath = resolve(process.cwd(), "../../../tests/fixtures/param_value_cases.json");
const cases: Case[] = JSON.parse(readFileSync(corpusPath, "utf-8")).cases;

describe("command parameter parity corpus", () => {
  it("has cases", () => {
    expect(cases.length).toBeGreaterThan(50);
  });

  for (const c of cases) {
    it(c.name, () => {
      const params = { p: c.param };
      const values = { p: c.typed };
      const held = c.posts === undefined;
      // Send Command, the Builder's Test tab and the audit.
      expect(commandParamsBlocked(params, values)).toBe(held);
      // A device action's button and setup wizard.
      expect(hasMissingRequired(params, values) || hasInvalidParams(params, values)).toBe(held);
      if (c.posts !== undefined) expect(coerceCommandParams(params, values)).toEqual(c.posts);
    });
  }
});

describe("validateParam", () => {
  it("leaves a value read from state, or one saved on this system, to the send", () => {
    expect(validateParam({ type: "integer", max: 10 }, "$var.level")).toBeNull();
    expect(validateParam({ pattern: "\\d{4}" }, "<saved on this system #0123456789abcdef>")).toBeNull();
  });

  it("says what to enter", () => {
    expect(validateParam({ type: "integer" }, "5.5")).toBe("Must be a whole number.");
    expect(validateParam({ type: "number" }, "0x10")).toBe("Must be a number.");
    expect(validateParam({ type: "integer", min: 1 }, "0")).toBe("Must be at least 1.");
    expect(validateParam({ type: "integer", max: 10 }, "11")).toBe("Must be at most 10.");
    expect(validateParam({ pattern: "\\d{3}" }, "12a")).toBe("Value doesn't match the required format.");
  });
});
