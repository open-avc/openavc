import { describe, it, expect } from "vitest";
import { STEP_FIELDS } from "../../api/projectValues.gen";
import type { MacroConfig, MacroStep } from "../../api/types";
import { STEP_TYPES, getStepType, macroToScript } from "./macroHelpers";

/**
 * A new step starts from its Add Step entry's `defaults()`, and the editor,
 * the step list and Convert to Script read a blank field as the step does.
 * Both are held to the server's table of what each step takes (STEP_FIELDS,
 * generated from core/macro_validation.py), which the server's own tests hold
 * to the steps the runtime runs.
 */

type FieldRule = {
  readonly kind: string;
  readonly required?: boolean;
  readonly nullable?: boolean;
  readonly default?: unknown;
  readonly words?: readonly string[];
  readonly min?: number;
};

const TABLE = STEP_FIELDS as unknown as Record<string, Record<string, FieldRule>>;

/** Each Add Step entry with the fields its new step starts with. */
const STARTS = STEP_TYPES.map((t) => {
  const { action, ...fields } = t.defaults();
  return { type: t.action, action, fields: fields as Record<string, unknown> };
});

describe("a new step's starting fields", () => {
  it.each(STARTS)("$type starts as itself", ({ type, action }) => {
    expect(action).toBe(type);
  });

  it.each(STARTS)("$type starts with only fields its step takes", ({ type, fields }) => {
    const takes = Object.keys(TABLE[type]);
    expect(Object.keys(fields).filter((name) => !takes.includes(name))).toEqual([]);
  });

  it.each(STARTS)("$type starts with every field its step needs", ({ type, fields }) => {
    const needs = Object.entries(TABLE[type]).filter(([, rule]) => rule.required).map(([name]) => name);
    expect(needs.filter((name) => !(name in fields))).toEqual([]);
  });

  it.each(STARTS)("$type starts each choice on a word the step takes", ({ type, fields }) => {
    for (const [name, rule] of Object.entries(TABLE[type])) {
      if (rule.words && name in fields) expect(rule.words).toContain(fields[name]);
    }
  });

  it.each(STARTS)("$type starts each time at the step's floor or above", ({ type, fields }) => {
    for (const [name, rule] of Object.entries(TABLE[type])) {
      if (rule.kind !== "seconds" || !(name in fields)) continue;
      const value = fields[name];
      if (value === null && rule.nullable) continue;
      expect(typeof value).toBe("number");
      expect(value as number).toBeGreaterThanOrEqual(rule.min ?? 0);
    }
  });
});

function convert(steps: MacroStep[]): string {
  return macroToScript({ id: "m", name: "M", steps } as MacroConfig);
}

describe("a blank or unknown field, as the step runs it", () => {
  it("names a blank Ask for Help by the message the step sends", () => {
    const summary = getStepType("help.request")!.summary({ action: "help.request" }, [], []);
    expect(summary).toBe(STEP_FIELDS["help.request"].message.default);
    expect(convert([{ action: "help.request", message: "  " }])).toContain(
      `# Ask for help: '${STEP_FIELDS["help.request"].message.default}'`,
    );
  });

  it("converts a timeout word this release does not know as the step runs it: the macro fails", () => {
    const src = convert([
      { action: "wait_until", condition: { key: "var.ready", operator: "truthy" }, timeout: 5, on_timeout: "retry" },
    ]);
    expect(src).toContain("raise TimeoutError(");
    expect(src).not.toContain("on_timeout: continue");
  });

  it("converts a timeout of continue as continue", () => {
    const src = convert([
      { action: "wait_until", condition: { key: "var.ready", operator: "truthy" }, timeout: 5, on_timeout: "continue" },
    ]);
    expect(src).toContain("break  # on_timeout: continue");
  });
});
