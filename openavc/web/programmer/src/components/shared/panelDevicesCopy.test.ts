import { describe, it, expect } from "vitest";

import { defaultPanelName, panelAppText } from "./panelDevicesCopy";

// A panel opened in the OpenAVC Panel app names the app and its version, so a
// tablet on an old version shows; a browser names neither.

describe("panelAppText", () => {
  it("names the app and its version", () => {
    expect(panelAppText({ app_version: "0.2.4" })).toBe("OpenAVC Panel 0.2.4");
  });

  it("says nothing for a browser", () => {
    expect(panelAppText({})).toBeNull();
    expect(panelAppText({ app_version: "" })).toBeNull();
  });
});

describe("defaultPanelName", () => {
  it("is the make and model the app names, and the address", () => {
    expect(defaultPanelName({ platform: "Lenovo TB311FU", address: "10.1.1.50" })).toBe(
      "Lenovo TB311FU at 10.1.1.50",
    );
  });
});
