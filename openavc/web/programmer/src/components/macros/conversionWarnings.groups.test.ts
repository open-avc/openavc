import { describe, it, expect } from "vitest";
import type { MacroConfig, MacroStep, TriggerConfig } from "../../api/types";
import { getConversionWarnings } from "./macroHelpers";

// A macro step's condition, or a trigger's guard, with an any or all group
// fails its step or keeps the trigger from firing. The script Convert to
// Script writes checks the condition's key alone, so it would act where the
// macro does not; the preview says so.

const GROUP = [{ key: "var.acme_b", operator: "eq", value: 1 }];
const grouped = { key: "var.acme_a", operator: "eq", value: 1, any: GROUP } as MacroStep["skip_if"];

const SAID =
  "A condition in this macro has an 'any' or 'all' group, which the macro cannot check, so its step " +
  "fails or its trigger does not fire. The script checks only the condition's key: remove the group " +
  "first, or write it into the script.";

function macro(steps: MacroStep[], triggers: TriggerConfig[] = []): MacroConfig {
  return { id: "m", name: "Acme", steps, triggers } as MacroConfig;
}

const delay = (extra: Partial<MacroStep> = {}): MacroStep => ({ action: "delay", seconds: 1, ...extra });

describe("Convert to Script on a condition with a group", () => {
  it("names a Skip If with a group", () => {
    expect(getConversionWarnings(macro([delay({ skip_if: grouped })]))).toContain(SAID);
  });

  it("names a Conditional's condition with a group inside a branch", () => {
    const inner: MacroStep = { action: "conditional", condition: grouped, then_steps: [], else_steps: [] };
    const outer: MacroStep = {
      action: "conditional", condition: { key: "var.acme_c", operator: "eq", value: 1 },
      then_steps: [inner], else_steps: [],
    };
    expect(getConversionWarnings(macro([outer]))).toContain(SAID);
  });

  it("names a trigger's guard with a group, once", () => {
    const trigger = {
      id: "t1", type: "startup", enabled: true, conditions: [grouped, grouped],
    } as TriggerConfig;
    expect(getConversionWarnings(macro([delay({ skip_if: grouped })], [trigger])).filter((w) => w === SAID))
      .toHaveLength(1);
  });

  it("says nothing of conditions with one key", () => {
    const plain = { key: "var.acme_a", operator: "eq", value: 1, any: [] } as MacroStep["skip_if"];
    expect(getConversionWarnings(macro([delay({ skip_if: plain })]))).not.toContain(SAID);
  });
});
