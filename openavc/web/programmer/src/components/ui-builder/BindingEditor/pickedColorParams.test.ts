import { describe, expect, it } from "vitest";
import { COLOR_FIELDS, COLOR_TOKENS, eventTokensFor } from "./eventTokens";
import { colorCommandGroups, pickedColorParams, tokensFirstFor } from "./pickedColorParams";

const byte = { type: "integer", min: 0, max: 255 };
const share = { type: "number", min: 0, max: 1 };
const light = { type: "child_id", child_type: "light", required: true };

describe("the parameters a picked color fills", () => {
  it.each([
    ["a code", "show_color", { color: { type: "string" } }, { color: "$value" }],
    ["a code, spelled the other way", "tint", { wall_colour: { type: "string" } }, { wall_colour: "$value" }],
    ["a code with or without its #", "show", { color: { type: "string", pattern: "^#?[0-9A-Fa-f]{6}$" } }, { color: "$value" }],
    ["a code that must have no #", "show", { color: { type: "string", pattern: "^[0-9A-Fa-f]{6}$" } }, { color: "$hex" }],
    ["a code usually written with no #", "show", { color: { type: "string", default: "FFFFFF" } }, { color: "$hex" }],
    ["three numbers in one text", "show", { rgb: { type: "string", pattern: "\\d+,\\d+,\\d+" } }, { rgb: "$rgb" }],
    [
      "channel levels in a row", "set_channels",
      { start: byte, values: { type: "string", label: "Values (comma-separated 0..255)" } }, { values: "$rgb" },
    ],
    [
      "0 to 255 each", "set_color", { light, red: byte, green: byte, blue: byte },
      { red: "$red", green: "$green", blue: "$blue" },
    ],
    [
      "0 to 1 each", "set_light_rgb", { light, red: share, green: share, blue: share },
      { red: "$red_fraction", green: "$green_fraction", blue: "$blue_fraction" },
    ],
    ["a place on the chart", "set_color_xy", { light, x: share, y: share }, { x: "$cie_x", y: "$cie_y" }],
  ])("%s", (_what, id, params, filled) => {
    expect(pickedColorParams(id, { params })).toEqual(filled);
  });

  it("reads the command's label for what its numbers are about", () => {
    const params = { x: share, y: share };
    expect(pickedColorParams("set_xy", { label: "Set Light Color", params })).toEqual({ x: "$cie_x", y: "$cie_y" });
  });

  it("fills one color, not the background with the same one", () => {
    const params = { text: { type: "string" }, color: { type: "string" }, background_color: { type: "string" } };
    expect(pickedColorParams("show_text", { params })).toEqual({ color: "$value" });
  });

  it.each([
    ["a place on a picture", "focus_window", { x: share, y: share }],
    ["the current sent to each color", "set_pixel_current", { red: byte, green: byte, blue: byte }],
    ["percentages, a balance", "set_color_balance", { red: { ...byte, max: 100 }, green: { ...byte, max: 100 }, blue: { ...byte, max: 100 } }],
    ["two of the three", "set_led_color", { red: byte, green: byte }],
    ["numbers that are not all alike", "set_color", { red: byte, green: share, blue: byte }],
    ["the order the colors are wired in", "configure", { color_order: { type: "string" } }],
    ["a list of named colors", "set_led", { color: { type: "enum", values: ["red", "green"] } }],
    ["a code with more than a color in it", "set_text", { color: { type: "string", default: "FFFFFFFF" } }],
    ["a list of outputs", "route", { outputs: { type: "string", help: "Comma-separated, like 1,2,3" } }],
    ["nothing at all", "blackout", {}],
  ])("leaves alone %s", (_what, id, params) => {
    expect(pickedColorParams(id, { params })).toEqual({});
  });

  it("leaves a command it was told nothing about", () => {
    expect(pickedColorParams("anything", undefined)).toEqual({});
  });
});

describe("the commands offered to a Color Picker", () => {
  it("puts the ones that take a color first", () => {
    const groups = colorCommandGroups({
      blackout: { label: "Blackout" },
      show_color: { label: "Show Color", params: { color: { type: "string" } } },
    });
    expect(groups?.map((g) => [g.label, g.options.map((o) => o.label)])).toEqual([
      ["Commands that take a color", ["Show Color"]],
      ["Other commands", ["Blackout"]],
    ]);
  });

  it("is the plain list for a device with none", () => {
    expect(colorCommandGroups({ blackout: { label: "Blackout" } })).toBeUndefined();
  });
});

describe("the values listed under $", () => {
  it("names each form, with what orange is in it", () => {
    expect(COLOR_TOKENS.map((t) => t.key)).toEqual(["value", ...COLOR_FIELDS]);
    expect(COLOR_TOKENS.every((t) => t.example !== undefined)).toBe(true);
  });

  it("starts with the form the parameter takes, so pressing $ puts it in", () => {
    const tokens = eventTokensFor("color_picker", "change");
    const ordered = tokensFirstFor("$cie_y", tokens);
    expect(ordered?.map((t) => t.key).slice(0, 3)).toEqual(["cie_y", "value", "hex"]);
    expect(ordered).toHaveLength(COLOR_TOKENS.length);
    expect(tokensFirstFor("$cie_y", tokens)).toBe(ordered);
  });

  it("is untouched on any other control, and where no form is known", () => {
    const slider = eventTokensFor("slider", "change");
    const picker = eventTokensFor("color_picker", "change");
    expect(tokensFirstFor("$red", slider)).toBe(slider);
    expect(tokensFirstFor(undefined, picker)).toBe(picker);
  });
});
