import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

// A meter's editor reads the meter as the deck does (deckReaders, held to the
// plugin): left unset beside an adjust with both bounds it draws on its own,
// and a bound left empty takes the adjust's.

import { MeterFields } from "./FieldEditors";

function modeOf(meter: unknown, bounds: unknown, allowAuto = true) {
  render(
    <MeterFields meter={meter as never} bounds={bounds} allowAuto={allowAuto} onChange={vi.fn()} />
  );
  return (screen.getByRole("combobox") as HTMLSelectElement).value;
}

describe("a meter's editor", () => {
  it("offers the automatic meter only beside both bounds", () => {
    modeOf(undefined, { min: null, max: 10 });
    expect(screen.getByText("Automatic (needs an adjust range)")).toBeTruthy();
  });

  it("counts bounds written as text", () => {
    modeOf(undefined, { min: "0", max: "10" });
    expect(screen.getByText("Automatic (from the adjust range)")).toBeTruthy();
  });

  it("reads a meter that is neither on nor off as automatic", () => {
    expect(modeOf(null, { min: 0, max: 10 })).toBe("auto");
  });

  it("reads it as off on a key, where nothing turns it on", () => {
    expect(modeOf(null, undefined, false)).toBe("off");
  });

  it("hints the adjust's bounds for a bound left empty", () => {
    modeOf({}, { min: -60, max: 12 });
    expect(screen.getByPlaceholderText("-60")).toBeTruthy();
    expect(screen.getByPlaceholderText("12")).toBeTruthy();
  });

  it("hints 0 to 100 when the bounds would not rise", () => {
    modeOf({ min: 90 }, { min: 20, max: 80 });
    expect(screen.getByPlaceholderText("100")).toBeTruthy();
  });
});
