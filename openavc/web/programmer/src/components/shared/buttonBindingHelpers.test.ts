import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  PRESS_CONFIG_KEYS,
  pressAfterActionEdit,
  pressListWith,
  pressParts,
  pressSettingsAlone,
  settingsFirst,
  withoutPressConfig,
} from "./buttonBindingHelpers";

const keep = { action: "macro", macro: "m" };
const other = { action: "state.set", key: "var.x", value: 2 };

describe("a first press entry that holds the press's settings alone", () => {
  // The corpus the server's press_settings_alone is held to as well
  // (tests/test_ui_press_settings.py).
  const { cases } = JSON.parse(
    readFileSync(resolve(process.cwd(), "../../../tests/fixtures/press_settings_alone_cases.json"), "utf-8"),
  ) as { cases: { entry: unknown; alone: boolean; why: string }[] };

  it.each(cases)("$why: $entry", ({ entry, alone }) => {
    expect(pressSettingsAlone(entry)).toBe(alone);
  });

  it("is asked of enough cases to mean something", () => {
    expect(cases.filter((c) => c.alone).length).toBeGreaterThan(4);
    expect(cases.filter((c) => !c.alone).length).toBeGreaterThan(20);
  });
});

describe("a list that opens with the press's settings alone", () => {
  const hold = { mode: "tap_hold", hold_action: keep };

  it("is a press list whose first entry is whole that way", () => {
    expect(settingsFirst("press", [hold])).toBe(true);
    expect(settingsFirst("press", [hold, keep])).toBe(true);
  });

  it("is no other list, and no press list that opens with an action or with half the settings", () => {
    expect(settingsFirst("release", [hold])).toBe(false);
    expect(settingsFirst("press", [keep, hold])).toBe(false);
    expect(settingsFirst("press", [{ mode: "tap_hold" }])).toBe(false);
    expect(settingsFirst("press", [])).toBe(false);
  });
});

describe("an action without the press's settings", () => {
  it("sheds every field the first action carries for the press, and keeps the rest", () => {
    const carried = Object.fromEntries(PRESS_CONFIG_KEYS.map((key) => [key, 1]));
    expect(withoutPressConfig({ ...keep, ...carried })).toEqual(keep);
    expect(withoutPressConfig({})).toEqual({});
  });
});

describe("the press list after the primary action is edited or removed", () => {
  const hold = { mode: "tap_hold", hold_threshold_ms: 900, hold_action: other };

  it("keeps the press's settings on the action written in its place, and the actions after it", () => {
    expect(pressAfterActionEdit({ ...keep, ...hold }, [other], { action: "macro", macro: "n" })).toEqual([
      { action: "macro", macro: "n", ...hold },
      other,
    ]);
  });

  it("promotes the next action on a remove, with the press's settings", () => {
    expect(pressAfterActionEdit({ ...keep, ...hold }, [other, keep], null)).toEqual([{ ...other, ...hold }, keep]);
  });

  it("has the promoted action shed the settings it carried itself, so the button presses as it did", () => {
    // Written on a later action they were never read; first, they would be.
    const stray = { ...other, mode: "toggle", toggle_key: "var.never_read", off_action: keep, on_label: "On" };
    expect(pressAfterActionEdit({ ...keep, ...hold }, [stray], null)).toEqual([{ ...other, ...hold }]);
    // A tap button stays a tap.
    expect(pressAfterActionEdit(keep, [stray, keep], null)).toEqual([other, keep]);
  });

  it("keeps the settings alone when the last action is removed, which the checks read as whole", () => {
    const left = pressAfterActionEdit({ ...keep, ...hold }, [], null);
    expect(left).toEqual([hold]);
    expect(pressSettingsAlone(left?.[0])).toBe(true);
  });

  it("leaves nothing when there is neither an action nor a setting to keep", () => {
    expect(pressAfterActionEdit(keep, [], null)).toBeNull();
  });

  it("promotes the next action object, never an entry that is not an action", () => {
    // Read as an action, "x" would become {0: "x"}, a first action that runs nothing.
    const extras = ["x", other] as unknown as Record<string, unknown>[];
    expect(pressAfterActionEdit({ ...keep, ...hold }, extras, null)).toEqual([{ ...other, ...hold }, "x"]);
    const none = ["x"] as unknown as Record<string, unknown>[];
    expect(pressAfterActionEdit({ ...keep, ...hold }, none, null)).toEqual([hold, "x"]);
    expect(pressAfterActionEdit(keep, none, null)).toBeNull();
  });
});

describe("where a press list's first action sits", () => {
  const toggle = { action: "macro", macro: "m", mode: "toggle", toggle_key: "var.on" };

  it("is the first entry on a touch panel, an entry that is not an action read as nothing", () => {
    expect(pressParts(["x", toggle, other], false)).toEqual({ leading: [], press: {}, extras: [toggle, other] });
    expect(pressParts([toggle, other], false)).toEqual({ leading: [], press: toggle, extras: [other] });
  });

  it("is the first action object on a control surface, the entries before it kept as they are", () => {
    expect(pressParts(["x", 5, toggle, other], true)).toEqual({ leading: ["x", 5], press: toggle, extras: [other] });
    expect(pressParts([toggle, "x", other], true)).toEqual({ leading: [], press: toggle, extras: ["x", other] });
  });

  it("is at the start when the list holds no action, so a first action written there replaces nothing that runs", () => {
    expect(pressParts(["x", 5], true)).toEqual({ leading: [], press: {}, extras: [5] });
    expect(pressParts([], true)).toEqual({ leading: [], press: {}, extras: [] });
  });

  it("is one action written alone, read either way", () => {
    for (const skip of [true, false]) {
      expect(pressParts(toggle, skip)).toEqual({ leading: [], press: toggle, extras: [] });
      for (const nothing of [undefined, null, "x", 5]) {
        expect(pressParts(nothing, skip)).toEqual({ leading: [], press: {}, extras: [] });
      }
    }
  });

  it("is written back with the entries before it where they were", () => {
    expect(pressListWith(["x", 5], [toggle, other])).toEqual(["x", 5, toggle, other]);
    expect(pressListWith([], [toggle])).toEqual([toggle]);
  });
});
