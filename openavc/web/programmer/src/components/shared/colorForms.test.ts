import { describe, expect, it } from "vitest";
import { COLOR_TEXT_FORMS } from "../../api/types";
import { colorCodeOf, holdsWholeColor, takesAsColor } from "./colorForms";

describe("a color a driver declares", () => {
  it("reads every way a device writes a whole color", () => {
    for (const written of Object.values(COLOR_TEXT_FORMS)) expect(colorCodeOf(written)).toBe("#FF8000");
  });

  it.each(["", "red", "#FF80", "FF8000FF", "300,0,0", "1,2", "$value"])("reads no color in %j", (text) => {
    expect(colorCodeOf(text)).toBeUndefined();
  });

  it("takes a code for any part of a color, and only where one is declared", () => {
    expect(takesAsColor({ color_form: "red" }, "#ff8000")).toBe(true);
    expect(takesAsColor({ color_form: "red" }, "FF8000")).toBe(false);
    expect(takesAsColor({}, "#FF8000")).toBe(false);
  });

  it("tells a whole color from a part of one", () => {
    expect(holdsWholeColor({ color_form: "rgb" })).toBe(true);
    expect(holdsWholeColor({ color_form: "red" })).toBe(false);
    expect(holdsWholeColor({})).toBe(false);
  });
});
