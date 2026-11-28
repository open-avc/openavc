import { describe, expect, it } from "vitest";
import { drawnDefaults, drawnValue, followedLabel, followedVariable, followedVariables } from "./themeReferences";

// The Builder draws a theme's element defaults as the panel does
// (modules/theme.js drawnDefaults); tests/test_builder_paint_mirror.py holds
// the two to the same answers. These are the cases that matter here.

describe("a theme default that names a variable", () => {
  it("is the variable the panel draws, else the stylesheet's own", () => {
    const defaults = { gauge_color: "var(accent)", gauge_bg_color: "var( surface )", text_color: "#ffffff" };
    expect(drawnDefaults(defaults, { accent: "#e91e63" })).toEqual({
      gauge_color: "#e91e63", gauge_bg_color: "#2a2a4a", text_color: "#ffffff",
    });
  });

  it("takes the stylesheet's own for a variable left blank", () => {
    expect(drawnValue("var(accent)", { accent: "" })).toBe("#2196F3");
  });

  it("leaves a CSS custom property to the browser and drops a name that is no variable", () => {
    expect(drawnDefaults({ a: "var(--accent)", b: "var(nothing)", c: null, d: 0 }, {})).toEqual({ a: "var(--accent)", c: null, d: 0 });
  });

  it("names what it follows", () => {
    expect(followedVariable("var(accent)")).toBe("accent");
    expect(followedVariable("var(--accent)")).toBeNull();
    expect(followedVariable("#2196f3")).toBeNull();
    expect(followedLabel("accent")).toBe("Accent");
    expect(followedVariables({ gauge: { gauge_color: "var(accent)", text_color: "#fff" }, label: { text_color: "#eee" } }))
      .toEqual({ gauge: { gauge_color: "accent" } });
  });
});
