import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { EnumValuesEditor } from "./EnumValuesEditor";

describe("EnumValuesEditor", () => {
  it("keeps the choices the author did not change when one is retyped", () => {
    // An imported `values: [on, off]` is [true, false], as it runs. Retyping
    // the first leaves the second the boolean the check still names, not
    // the word "false", which would pass and send the wrong word.
    const onChange = vi.fn();
    render(<EnumValuesEditor values={[true, false, 3]} onChange={onChange} />);
    const first = screen.getByDisplayValue("true");
    fireEvent.change(first, { target: { value: "on" } });
    expect(onChange).toHaveBeenLastCalledWith(["on", false, 3]);
  });

  it("keeps a labelled choice's value when only its label changes", () => {
    const onChange = vi.fn();
    render(<EnumValuesEditor values={[{ value: 1, label: "One" }]} onChange={onChange} />);
    fireEvent.change(screen.getByDisplayValue("One"), { target: { value: "First" } });
    expect(onChange).toHaveBeenLastCalledWith([{ value: 1, label: "First" }]);
  });
});
