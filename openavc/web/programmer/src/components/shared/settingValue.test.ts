import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { readSettingValue, settingStartText } from "./settingValue";
import { usableNumber } from "./usableNumber";

// The platform's case table (tests/test_setting_value_cases.py runs it against
// drivers/param_validation.py). Read off disk: the corpus lives outside this
// Vite project, and vitest runs with openavc/web/programmer as its cwd.
type Case = { name: string; setting: Record<string, unknown> | null; typed: string; value?: unknown; refused?: boolean };
const corpusPath = resolve(process.cwd(), "../../../tests/fixtures/setting_value_cases.json");
const cases: Case[] = JSON.parse(readFileSync(corpusPath, "utf-8")).cases;

describe("setting value parity corpus", () => {
  it("has cases", () => {
    expect(cases.length).toBeGreaterThan(40);
  });

  for (const c of cases) {
    it(c.name, () => {
      const reading = readSettingValue(c.setting, c.typed);
      if (c.refused) expect(reading.ok).toBe(false);
      else expect(reading).toEqual({ ok: true, value: c.value });
    });
  }
});

describe("a refusal", () => {
  it("says what to enter", () => {
    expect(readSettingValue({ type: "integer", min: 1, max: 10 }, "0")).toEqual({ ok: false, error: "Must be at least 1." });
    expect(readSettingValue({ type: "integer", min: 1, max: 10 }, "11")).toEqual({ ok: false, error: "Must be at most 10." });
    expect(readSettingValue({ type: "integer" }, "1.5")).toEqual({ ok: false, error: "Enter a whole number." });
    expect(readSettingValue({ type: "number" }, "")).toEqual({ ok: false, error: "Enter a number." });
    expect(readSettingValue({ type: "boolean" }, "")).toEqual({ ok: false, error: "Choose Yes or No." });
    expect(readSettingValue({ type: "string", regex: "\\d+" }, "a1")).toEqual({
      ok: false, error: "Doesn't match the required format (\\d+).",
    });
    expect(readSettingValue({ type: "enum", values: [{ value: "0f", label: "Multi Channel" }, "10"] }, "x")).toEqual({
      ok: false, error: "Enter one of: Multi Channel, 10.",
    });
  });

  it("never repeats what was typed", () => {
    const login = readSettingValue({ type: "integer", secret: true } as never, "48x21");
    expect(login.ok).toBe(false);
    expect(JSON.stringify(login)).not.toContain("48x21");
  });
});

describe("usableNumber", () => {
  it("reads numbers and the text Python's float() reads", () => {
    expect(usableNumber(5)).toBe(5);
    expect(usableNumber(" 1e3 ")).toBe(1000);
    expect(usableNumber("1_000.5")).toBe(1000.5);
    expect(usableNumber("+.5")).toBe(0.5);
  });

  it("reads no boolean, infinity, NaN or text float() refuses", () => {
    for (const value of [true, false, Infinity, NaN, null, undefined, "", "0x10", "0b1", "1__0", "_1", "1_", "1e", "Infinity", "12abc"]) {
      expect(usableNumber(value)).toBeNull();
    }
  });
});

describe("settingStartText", () => {
  const input = { type: "enum", values: [{ value: "hdmi1", label: "HDMI 1" }, { value: "hdmi2", label: "HDMI 2" }] };

  it("starts a Yes / No on the answer its value means, else No", () => {
    expect(settingStartText({ type: "boolean" }, true)).toBe("true");
    expect(settingStartText({ type: "boolean" }, "ON")).toBe("true");
    expect(settingStartText({ type: "boolean" }, 0)).toBe("false");
    expect(settingStartText({ type: "boolean" }, undefined)).toBe("false");
    expect(settingStartText({ type: "boolean" }, "maybe")).toBe("false");
  });

  it("starts a choice on the option its value or label names, else the first", () => {
    expect(settingStartText(input, "hdmi2")).toBe("hdmi2");
    expect(settingStartText(input, "HDMI 2")).toBe("hdmi2");
    expect(settingStartText(input, undefined)).toBe("hdmi1");
    expect(settingStartText(input, "dvi")).toBe("hdmi1");
    expect(settingStartText({ type: "enum", values: [] }, "x")).toBe("x");
  });

  it("starts anything else on its value's text", () => {
    expect(settingStartText({ type: "integer" }, 20)).toBe("20");
    expect(settingStartText({ type: "string" }, null)).toBe("");
    expect(settingStartText(undefined, "Amp")).toBe("Amp");
  });
});
