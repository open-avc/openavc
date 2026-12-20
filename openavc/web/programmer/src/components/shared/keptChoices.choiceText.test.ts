import { describe, it, expect } from "vitest";
import { choiceText } from "./keptChoices";

// A declared choice as one line of text, for a list that shows a driver's
// choices: the value the device reports, its label after it.

describe("choiceText", () => {
  it("says a bare choice as its value", () => {
    expect(choiceText("partial")).toBe("partial");
    expect(choiceText(3)).toBe("3");
  });

  it("says a labeled choice as its value, then its label", () => {
    expect(choiceText({ value: "lock_on", label: "Locked" })).toBe("lock_on (Locked)");
  });

  it("says no label that is empty or the value again", () => {
    expect(choiceText({ value: "on", label: "" })).toBe("on");
    expect(choiceText({ value: "on", label: "on" })).toBe("on");
    expect(choiceText({ value: 1 })).toBe("1");
  });
});
