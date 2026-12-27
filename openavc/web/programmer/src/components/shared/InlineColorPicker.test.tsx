/** The color field's two sizes: a compact one for a settings row, and one that
 *  matches the other fields of a form. */

import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { InlineColorPicker } from "./InlineColorPicker";

const box = (wide: boolean) => {
  render(<InlineColorPicker value="#ff8000" onChange={vi.fn()} size="md" wide={wide} />);
  return screen.getByDisplayValue("#ff8000").style;
};

describe("InlineColorPicker", () => {
  it("takes the look of the form's own fields when it fills the row", () => {
    const style = box(true);
    expect([style.padding, style.fontSize, style.border, style.width]).toEqual(["", "", "", ""]);
    expect(style.flexGrow).toBe("1");
  });

  it("stays compact in a settings row", () => {
    const style = box(false);
    expect([style.padding, style.width]).toEqual(["4px 6px", "80px"]);
  });
});
