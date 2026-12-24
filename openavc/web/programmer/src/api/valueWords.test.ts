import { describe, expect, it } from "vitest";
import { asNumber } from "./valueWords";

describe("asNumber", () => {
  it("reads a number, and text that spells one", () => {
    expect(asNumber(5)).toBe(5);
    expect(asNumber(" 1e3 ")).toBe(1000);
    expect(asNumber("-.5")).toBe(-0.5);
  });

  it("reads no number from an infinity or NaN, written as a number or as text", () => {
    expect(asNumber(Infinity)).toBeNull();
    expect(asNumber(-Infinity)).toBeNull();
    expect(asNumber(NaN)).toBeNull();
    expect(asNumber("1e400")).toBeNull();
    expect(asNumber("-1e400")).toBeNull();
  });

  it("reads no number from a boolean or text that is no number", () => {
    expect(asNumber(true)).toBeNull();
    expect(asNumber("1_000")).toBeNull();
    expect(asNumber("inf")).toBeNull();
    expect(asNumber("\u0661\u0662")).toBeNull();
  });
});
