import { describe, it, expect } from "vitest";
import { listMark, statusDotLook } from "./pluginsView.helpers";

// The Installed list's dot and mark for each status, as the list drew them
// before the looks moved here, plus "load_failed".

describe("statusDotLook", () => {
  it.each([
    ["running", false, "var(--color-success)", "Running", false],
    ["running", true, "var(--color-success)", "Running", true],
    ["error", false, "var(--color-error)", "Error", false],
    ["error", true, "var(--color-error)", "Error", true],
    ["load_failed", false, "var(--color-error)", "Did not load", true],
    ["missing", false, "var(--color-warning, #f59e0b)", "Not installed", true],
    ["incompatible", false, "#f97316", "Incompatible platform", true],
    ["stopped", true, "#f97316", "Incompatible platform", true],
    ["stopped", false, "var(--text-muted)", "Stopped", false],
    ["constructor", false, "var(--text-muted)", "Stopped", false],
  ])("%s (incompatible %s)", (status, incompatible, color, title, triangle) => {
    expect(statusDotLook(status, incompatible)).toEqual({ color, title, triangle });
  });
});

describe("listMark", () => {
  it.each([
    ["missing", true, " (not installed)", "var(--color-warning, #f59e0b)"],
    ["load_failed", false, " (did not load)", "var(--color-error)"],
    ["stopped", true, " (incompatible)", "var(--color-warning, #f59e0b)"],
    ["running", false, "", "var(--text-muted)"],
  ])("%s (incompatible %s)", (status, incompatible, suffix, color) => {
    expect(listMark(status, incompatible)).toEqual({ suffix, color });
  });

  it.each([
    ["stopped", false, " (needs attention)"],
    ["running", false, " (needs attention)"],
    ["load_failed", false, " (did not load)"],
    ["stopped", true, " (incompatible)"],
  ])("%s with something unmet (incompatible %s)", (status, incompatible, suffix) => {
    expect(listMark(status, incompatible, true).suffix).toBe(suffix);
  });
});
