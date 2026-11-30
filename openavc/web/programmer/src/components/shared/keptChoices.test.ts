import { describe, expect, it } from "vitest";
import { choiceValue, keptChoices } from "./keptChoices";

describe("keptChoices", () => {
  it("keeps a choice the author did not change as the file gave it", () => {
    // An imported [on, off] arrives as [true, false]; retyping the first
    // leaves the second the boolean the check still names.
    expect(keptChoices([true, false], ["on", "false"])).toEqual(["on", false]);
  });

  it("keeps numbers as numbers", () => {
    expect(keptChoices([1, 2, 3], ["1", "2", "3", "4"])).toEqual([1, 2, 3, "4"]);
  });

  it("matches a kept choice wherever it sat, once", () => {
    expect(keptChoices([true, false], ["false"])).toEqual([false]);
    expect(keptChoices([1, 2], ["2", "1"])).toEqual([2, 1]);
    expect(keptChoices([1], ["1", "1"])).toEqual([1, "1"]);
  });

  it("takes the text typed when there was no list", () => {
    expect(keptChoices(undefined, ["on", "off"])).toEqual(["on", "off"]);
  });
});

describe("choiceValue", () => {
  it("reads a labelled entry's value and a bare entry as itself", () => {
    expect(choiceValue({ value: true, label: "On" })).toBe(true);
    expect(choiceValue(2)).toBe(2);
  });
});
