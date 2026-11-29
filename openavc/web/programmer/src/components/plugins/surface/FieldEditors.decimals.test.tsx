import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A deck key, a touch-strip zone, an info-screen item and a dial readout show
// a live value's decimals as a touch panel label does, set beside its unit.
// The box takes the panel's range, and a dial's count goes with its readout
// when the strip is taken over.

import { defaultZonesFromDials } from "./deckHelpers";
import { ShownDecimalsField, UnitAndDecimalsFields } from "./FieldEditors";

function renderBox(value?: number) {
  const onChange = vi.fn();
  render(<ShownDecimalsField owner="key-0" value={value} onChange={onChange} />);
  const box = screen.getByPlaceholderText("As reported") as HTMLInputElement;
  return { box, onChange };
}

function typeAndLeave(box: HTMLInputElement, text: string) {
  fireEvent.focus(box);
  fireEvent.change(box, { target: { value: text } });
  fireEvent.blur(box);
}

describe("a deck value's decimals", () => {
  it("is labelled beside the unit", () => {
    renderBox();
    expect(screen.getByText("Shown decimals")).toBeTruthy();
  });

  it("takes a count in range", () => {
    const { box, onChange } = renderBox();
    typeAndLeave(box, "2");
    expect(onChange).toHaveBeenLastCalledWith(2);
  });

  it("brings a count past the panel's range back inside it", () => {
    const { box, onChange } = renderBox();
    typeAndLeave(box, "50");
    expect(onChange).toHaveBeenLastCalledWith(20);
  });

  it("emptied, shows the value as reported", () => {
    const { box, onChange } = renderBox(2);
    typeAndLeave(box, "");
    expect(onChange).toHaveBeenLastCalledWith(undefined);
  });

  it("sits beside the unit, each edit handed on as its own field", () => {
    const onChange = vi.fn();
    render(<UnitAndDecimalsFields owner="zone/0" unit="A" decimals={2} onChange={onChange} />);
    fireEvent.change(screen.getByPlaceholderText("dB, %"), { target: { value: "dB" } });
    expect(onChange).toHaveBeenLastCalledWith({ unit: "dB" });
    typeAndLeave(screen.getByPlaceholderText("As reported") as HTMLInputElement, "1");
    expect(onChange).toHaveBeenLastCalledWith({ display_decimals: 1 });
  });

  it("is left out where the value is fixed text", () => {
    render(<UnitAndDecimalsFields owner="info" unit="" decimals={undefined} showDecimals={false} onChange={vi.fn()} />);
    expect(screen.queryByText("Shown decimals")).toBeNull();
    expect(screen.getByText("Unit")).toBeTruthy();
  });

  it("goes with a dial's readout when the strip is taken over", () => {
    const zones = defaultZonesFromDials(
      [{ index: 0, unit: "A", display_decimals: 2, adjust: { key: "var.amps" } }],
      2,
    );
    expect(zones[0].display_decimals).toBe(2);
    expect(zones[1].display_decimals).toBeUndefined();
  });
});
