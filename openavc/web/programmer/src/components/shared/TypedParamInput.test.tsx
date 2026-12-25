/** A fixed color for a parameter whose driver declares one: picked or typed. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { DriverParamDef } from "../../api/types";
import { ParamInput } from "./ParamInput";

const show = (def: Partial<DriverParamDef>, value: string) =>
  render(<ParamInput def={def} value={value} onChange={() => {}} />).container;
const swatch = (scope: HTMLElement) =>
  Array.from(scope.querySelectorAll("div")).find((el) => el.style.backgroundColor)?.style.backgroundColor;

describe("a parameter that declares a color", () => {
  it.each([["code", "#FF8000"], ["hex", "FF8000"], ["rgb", "255,128,0"]] as const)("draws %s as the color it is", (form, written) => {
    const box = show({ type: "string", color_form: form }, written);
    expect(swatch(box)).toBe("rgb(255, 128, 0)");
    expect(screen.getByDisplayValue(written)).toBeTruthy();
  });

  it("shows its default as the color it will be when left empty", () => {
    expect(swatch(show({ type: "string", color_form: "rgb", default: "255,128,0" }, ""))).toBe("rgb(255, 128, 0)");
  });

  it("is a number to type for one part of a color, until it holds a whole one", () => {
    const red = { type: "integer", min: 0, max: 255, color_form: "red" } as const;
    expect(show(red, "128").querySelector("input")?.type).toBe("number");
    const held = show(red, "#FF8000");
    expect(swatch(held)).toBe("rgb(255, 128, 0)");
    expect(held.textContent).not.toContain("Must be");
  });

  it("is plain text where none is declared", () => {
    expect(swatch(show({ type: "string" }, "#FF8000"))).toBeUndefined();
  });
});
