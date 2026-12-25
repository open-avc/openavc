// The Color Picker's settings: the parts it shows, and its swatch list.

import { useState } from "react";
import { describe, it, expect } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import type { UIElement } from "../../../api/types";
import { COLOR_PICKER } from "../../../api/projectValues.gen";
import { createDefaultElement } from "../newElement";
import { ColorPickerFields } from "./ColorPickerFields";

/** The fields over an element that takes its edits, as the Builder's does. */
function edit(patch: Partial<UIElement> = {}) {
  const now = { element: { ...createDefaultElement("color_picker", new Set()), ...patch } as UIElement };
  function Harness() {
    const [element, setElement] = useState(now.element);
    now.element = element;
    return <ColorPickerFields element={element} onChange={(change) => setElement((was) => ({ ...was, ...change }))} />;
  }
  render(<Harness />);
  return now;
}

const box = (name: string) => screen.getByRole("checkbox", { name }) as HTMLInputElement;
const row = (n: number) => within(screen.getByRole("group", { name: `Swatch ${n}` }));

describe("the parts a Color Picker shows", () => {
  it("starts with the color area and the swatches", () => {
    edit();
    expect([box("Color area").checked, box("Brightness").checked, box("Swatches").checked]).toEqual([true, false, true]);
  });

  it("keeps the last of the color area and the swatches on", () => {
    const now = edit();
    fireEvent.click(box("Swatches"));
    expect(now.element.show_swatches).toBe(false);
    expect(box("Color area").disabled).toBe(true);
    expect(screen.queryByText("Add Swatch")).toBeNull();
    fireEvent.click(box("Swatches"));
    fireEvent.click(box("Color area"));
    expect(now.element.show_color_area).toBe(false);
    expect(box("Swatches").disabled).toBe(true);
    // A shape is the color area's.
    expect(screen.queryByText("Wheel")).toBeNull();
  });

  it("reads a picker with nothing written as the panel draws it", () => {
    edit({ show_color_area: undefined, show_swatches: undefined, show_brightness: undefined, picker_shape: undefined, swatches: undefined });
    expect([box("Color area").checked, box("Brightness").checked, box("Swatches").checked]).toEqual([true, false, true]);
    expect(screen.getAllByRole("group")).toHaveLength(COLOR_PICKER.default_swatches.length);
  });
});

describe("a Color Picker's swatches", () => {
  it("changes, moves, removes and adds one", () => {
    const now = edit({ swatches: ["#ff0000", "#00ff00", "#0000ff"] });
    fireEvent.change(row(2).getByRole("textbox"), { target: { value: "#123456" } });
    expect(now.element.swatches).toEqual(["#ff0000", "#123456", "#0000ff"]);
    fireEvent.click(row(2).getByTitle("Move up"));
    expect(now.element.swatches).toEqual(["#123456", "#ff0000", "#0000ff"]);
    fireEvent.click(row(1).getByTitle("Move down"));
    expect(now.element.swatches).toEqual(["#ff0000", "#123456", "#0000ff"]);
    fireEvent.click(row(1).getByTitle("Remove swatch"));
    expect(now.element.swatches).toEqual(["#123456", "#0000ff"]);
    fireEvent.click(screen.getByText("Add Swatch"));
    // The first usual color not in the list yet.
    expect(now.element.swatches).toEqual(["#123456", "#0000ff", "#ff0000"]);
  });

  it("cannot move the first one up or the last one down", () => {
    edit({ swatches: ["#ff0000", "#00ff00"] });
    expect(row(1).getByTitle("Move up")).toHaveProperty("disabled", true);
    expect(row(2).getByTitle("Move down")).toHaveProperty("disabled", true);
  });

  it("stops at the most a picker holds", () => {
    const now = edit({ swatches: Array(COLOR_PICKER.most_swatches).fill("#ff0000") });
    const add = screen.getByText("Add Swatch").closest("button")!;
    expect(add.disabled).toBe(true);
    fireEvent.click(add);
    expect(now.element.swatches).toHaveLength(COLOR_PICKER.most_swatches);
  });
});
