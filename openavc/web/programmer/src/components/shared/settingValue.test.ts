import { describe, expect, it } from "vitest";
import { settingStartText } from "./settingValue";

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
