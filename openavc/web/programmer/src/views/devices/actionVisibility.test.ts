import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { evalVisibleWhen } from "./actionVisibility";
import { OPERATORS, OPERATOR_ALIASES } from "../../api/conditionOperators.gen";
import type { ActionVisibleWhen } from "../../api/types";

const state = { "device.amp.mode": "on" };
const when = (vw: unknown) => evalVisibleWhen(vw as ActionVisibleWhen, state, "amp");

describe("evalVisibleWhen: an operator nobody knows", () => {
  it("never holds, so an action shown only by it stays hidden", () => {
    const unknown = { key: "device.$id.mode", operator: "contains", value: "on" };
    expect(when({ key: "device.$id.mode", operator: "eq", value: "on" })).toBe(true);
    expect(when(unknown)).toBe(false);
    expect(when({ all: [{ key: "device.$id.mode", operator: "eq", value: "on" }, unknown] })).toBe(false);
    expect(when({ any: [unknown] })).toBe(false);
  });
});

describe("evalVisibleWhen: every spelling of an operator", () => {
  const level = (operator: string, value: unknown) =>
    evalVisibleWhen({ key: "device.$id.level", operator, value } as ActionVisibleWhen, { "device.amp.level": 5 }, "amp");

  it.each(Object.entries(OPERATOR_ALIASES))("reads %s as %s", (alias, canonical) => {
    for (const value of [4, 5, 6]) expect(level(alias, value)).toBe(level(canonical, value));
  });

  it("reads each operator by its own name", () => {
    expect(OPERATORS.map((op) => [op, level(op, 5)])).toEqual([
      ["eq", true], ["ne", false], ["gt", false], ["lt", false],
      ["gte", true], ["lte", true], ["truthy", true], ["falsy", false],
    ]);
  });
});

// The platform's corpora, read off disk as conditionEval.test.ts reads them:
// the device page shows or hides, so it answers in the rule's surface mode,
// and an operator the rule refuses never holds.
type Answer = { name: string; expected: boolean | "error"; surface?: boolean };
type ParityCase = Answer & { op: string; actual: unknown; target: unknown };
type ReferenceCase = Answer & { op: string; actual: unknown; value: unknown; state: Record<string, unknown> };
type BlockCase = Answer & { block: ActionVisibleWhen; state: Record<string, unknown> };

const fixture = (name: string) =>
  JSON.parse(readFileSync(resolve(process.cwd(), "../../../tests/fixtures", name), "utf-8"));
const PARITY = fixture("condition_parity_cases.json");
const CASES: ParityCase[] = PARITY.cases;
const BLOCKS: BlockCase[] = PARITY.blocks;
const REFERENCES: ReferenceCase[] = fixture("condition_reference_cases.json").cases;
const named = <T extends Answer>(cases: T[]) => cases.map((c) => [c.name, c] as const);
const shownAs = (c: Answer) => (c.expected === "error" ? false : (c.surface ?? c.expected));
const KEY = "device.$id.level";
const OWN_KEY = "device.amp.level";

describe("evalVisibleWhen: the platform's comparison", () => {
  it.each(named(CASES))("%s", (_name, c) => {
    const state = c.actual === null ? {} : { [OWN_KEY]: c.actual };
    expect(evalVisibleWhen({ key: KEY, operator: c.op, value: c.target } as ActionVisibleWhen, state, "amp"))
      .toBe(shownAs(c));
  });
});

describe("evalVisibleWhen: a value that names a key", () => {
  it.each(named(REFERENCES))("%s", (_name, c) => {
    const vw = { key: KEY, operator: c.op, value: c.value } as ActionVisibleWhen;
    expect(evalVisibleWhen(vw, { ...c.state, [OWN_KEY]: c.actual }, "amp")).toBe(shownAs(c));
  });

  it("reads $id in the key a value names as this device", () => {
    const vw = { key: "device.$id.input", value: "$device.$id.wanted" } as ActionVisibleWhen;
    expect(evalVisibleWhen(vw, { "device.amp.input": "HDMI", "device.amp.wanted": "hdmi" }, "amp")).toBe(true);
    expect(evalVisibleWhen(vw, { "device.amp.input": "HDMI", "device.amp.wanted": "usb" }, "amp")).toBe(false);
  });
});

describe("evalVisibleWhen: a block with several parts", () => {
  it.each(named(BLOCKS))("%s", (_name, c) => {
    expect(evalVisibleWhen(c.block, c.state, "amp")).toBe(shownAs(c));
  });
});
