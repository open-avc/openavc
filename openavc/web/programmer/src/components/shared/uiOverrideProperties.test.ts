import { describe, expect, it } from "vitest";
import { ELEMENT_TYPES } from "../ui-builder/uiBuilderHelpers";
import { UI_OVERRIDE_PROPERTIES, uiOverridesFor } from "./uiOverrideProperties";

// A key the picker offers and the panel ignores is a control an integrator
// sets and watches do nothing. `ui.<id>.url` is read on a Web Page element
// and on nothing else, so it is offered there and nowhere else.

const names = (type: string | undefined) => uiOverridesFor(type).map((p) => p.name);

describe("the overrides offered for a control", () => {
  it("are the ones every control takes, on a control that is not a Web Page", () => {
    const everywhere = ["label", "visible", "bg_color", "text_color", "opacity"];
    expect(names("button").sort()).toEqual([...everywhere].sort());
    expect(names("label")).toEqual(names("button"));
    expect(names(undefined)).toEqual(names("button"));
  });

  it("add the URL on a Web Page element", () => {
    expect(names("web")).toEqual([...names("button"), "url"]);
  });

  it("name only control types the palette has", () => {
    const palette = new Set(ELEMENT_TYPES.map((t) => t.type));
    for (const prop of UI_OVERRIDE_PROPERTIES) {
      for (const type of prop.appliesTo ?? []) expect(palette.has(type)).toBe(true);
    }
  });
});
