import { describe, expect, it } from "vitest";
import { CONFIDENCE_LEVELS } from "../../api/types";
import { CONFIDENCE_WORDS, confidenceRank } from "./confidenceLevels";

describe("confidence levels", () => {
  it("words every level the contract lists, and nothing else", () => {
    expect(Object.keys(CONFIDENCE_WORDS)).toEqual([...CONFIDENCE_LEVELS]);
  });

  it("ranks the levels strongest first, and anything else below them", () => {
    expect(confidenceRank("full")).toBeGreaterThan(confidenceRank("partial"));
    expect(confidenceRank("partial")).toBeGreaterThan(confidenceRank("untested"));
    expect(confidenceRank("untested")).toBeGreaterThan(0);
    expect(confidenceRank("certified")).toBe(0);
    expect(confidenceRank(null)).toBe(0);
    expect(confidenceRank(undefined)).toBe(0);
  });
});
