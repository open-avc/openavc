import { describe, expect, it } from "vitest";
import { COLOR_FIELDS, COLOR_TOKENS, eventTokensFor } from "./eventTokens";
import { commandFilling, pickedColorParams } from "./pickedColorParams";

const byte = { type: "integer", min: 0, max: 255 };
const light = { type: "child_id", child_type: "light", required: true };

const commands = {
  blackout: { label: "Blackout" },
  show: { label: "Show Color", params: { tone: { type: "string", color_form: "code" }, fade: { type: "number" } } },
  set_color: { label: "Set Color", params: { color: { type: "string" } } },
};
const picker = eventTokensFor("color_picker", "change");
const slider = eventTokensFor("slider", "change");

describe("the parameters a picked color fills", () => {
  it.each([
    ["a whole color", { tone: { type: "string", color_form: "hex" } }, ["tone"]],
    [
      "each part of one",
      { light, r: { ...byte, color_form: "red" }, g: { ...byte, color_form: "green" }, b: { ...byte, color_form: "blue" } },
      ["r", "g", "b"],
    ],
    ["a place on the chart", { x: { type: "number", color_form: "cie_x" }, y: { type: "number", color_form: "cie_y" } }, ["x", "y"]],
    [
      "one color, not the background with the same one",
      { text: { type: "string" }, front: { type: "string", color_form: "code" }, back: { type: "string", color_form: "hex" } },
      ["front"],
    ],
    ["nothing by its name alone", { color: { type: "string" }, red: byte, green: byte, blue: byte }, []],
  ])("%s", (_what, params, filled) => {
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

describe("the values listed under $", () => {
  it("names each form, with what orange is in it", () => {
    expect(COLOR_TOKENS.map((t) => t.key)).toEqual(["value", ...COLOR_FIELDS]);
    expect(COLOR_TOKENS.every((t) => t.example !== undefined)).toBe(true);
  });
});
