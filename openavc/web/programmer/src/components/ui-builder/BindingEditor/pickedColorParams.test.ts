import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { COLOR_FIELDS, COLOR_TOKENS, eventTokensFor } from "./eventTokens";
import { commandFilling, pickedColorParams } from "./pickedColorParams";

const commands = {
  blackout: { label: "Blackout" },
  show: { label: "Show Color", params: { tone: { type: "string", color_form: "code" }, fade: { type: "number" } } },
  set_color: { label: "Set Color", params: { color: { type: "string" } } },
};
const dims = {
  ...commands,
  dim: { label: "Set Level", params: { level: { type: "integer", color_form: "brightness" }, fade: { type: "number" } } },
  tint: {
    label: "Set Hue", params: {
      hue: { type: "number", color_form: "hue" }, sat: { type: "number", color_form: "saturation" }, bri: { type: "number", color_form: "brightness" },
    },
  },
};
const picker = eventTokensFor({ type: "color_picker" }, "change");
const slider = eventTokensFor({ type: "slider" }, "change");

/** The server's twin (openavc/ui/color_lights.py `picked_params`) reads the same cases. */
interface Case { what: string; params: Record<string, unknown>; filled: string[] }
const cases: Case[] = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/picked_params_cases.json"), "utf-8"),
);

describe("the parameters a picked color fills", () => {
  it.each(cases)("$what", ({ params, filled }) => {
    expect(pickedColorParams({ params })).toEqual(Object.fromEntries(filled.map((name) => [name, "$value"])));
  });

  it("is none for a command it was told nothing about", () => {
    expect(pickedColorParams(undefined)).toEqual({});
  });
});

describe("a Color Picker's command form", () => {
  const filling = commandFilling(commands, picker);

  it("puts the commands whose driver says they take a color first", () => {
    expect(filling.groups?.map((g) => [g.label, g.options.map((o) => o.label)])).toEqual([
      ["Commands that take a color", ["Show Color"]],
      ["Other commands", ["Blackout", "Set Color"]],
    ]);
  });

  it("is the plain list for a device with none", () => {
    expect(commandFilling({ blackout: commands.blackout }, picker).groups).toBeUndefined();
  });

  it("starts the command with the color filled in", () => {
    expect(filling.start("show")).toEqual({ tone: "$value" });
    expect(filling.start("set_color")).toEqual({});
  });

  it("offers a declared color the color alone, and any other parameter every form", () => {
    expect(filling.tokens("show", "tone")?.map((t) => t.label)).toEqual(["Picked color"]);
    expect(filling.tokens("show", "fade")).toBe(picker);
    expect(filling.tokens("set_color", "color")).toBe(picker);
  });

  it("says what to do about a command whose driver says nothing, until it is filled", () => {
    expect(filling.hint("set_color", {})).toContain("Press $");
    expect(filling.hint("set_color", { color: "$hex" })).toBeUndefined();
    expect(filling.hint("show", {})).toBeUndefined();
    expect(filling.hint("blackout", {})).toBeUndefined();
  });

  it("is an ordinary form on any other control", () => {
    const plain = commandFilling(commands, slider);
    expect(plain.groups).toBeUndefined();
    expect(plain.start("show")).toEqual({});
    expect(plain.tokens("show", "tone")).toBe(slider);
    expect(plain.hint("set_color", {})).toBeUndefined();
  });
});

describe("a brightness bar's command form", () => {
  const bar = eventTokensFor({ type: "color_picker", min: 0, max: 254 }, "brightness");
  const filling = commandFilling(dims, bar);

  it("puts the light's dimmer first, and not a command that sets its color too", () => {
    expect(filling.groups?.map((g) => [g.label, g.options.map((o) => o.label)])).toEqual([
      ["Commands that set the brightness", ["Set Level"]],
      ["Other commands", ["Blackout", "Show Color", "Set Color", "Set Hue"]],
    ]);
  });

  it("starts the command with the brightness filled in", () => {
    expect(filling.start("dim")).toEqual({ level: "$value" });
    expect(filling.start("show")).toEqual({});
  });

  it("says what to do about a command whose driver marks no brightness", () => {
    expect(filling.hint("set_color", {})).toContain("choose Brightness");
    expect(filling.hint("dim", {})).toBeUndefined();
  });

  it("names the range the bar sends, and tests with half of it", () => {
    expect(bar).toMatchObject([{ key: "value", label: "Brightness, 0 to 254", example: 127 }]);
    expect(eventTokensFor({ type: "color_picker" }, "brightness")).toMatchObject([{ label: "Brightness, 0 to 100", example: 50 }]);
  });

  it("is not offered as a command that takes a color", () => {
    expect(commandFilling(dims, picker).groups?.[0].options.map((o) => o.label)).toEqual(["Show Color", "Set Hue"]);
  });
});

describe("the values listed under $", () => {
  it("names each form, with what orange is in it", () => {
    expect(COLOR_TOKENS.map((t) => t.key)).toEqual(["value", ...COLOR_FIELDS]);
    expect(COLOR_TOKENS.every((t) => t.example !== undefined)).toBe(true);
  });
});
