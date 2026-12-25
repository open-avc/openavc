// The Color Picker's layout, over the cases tests/test_color_picker_layout.py runs
// against the server's rule and the panel's copy.

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { UIElement } from "../../api/types";
import { isWide, pickerFloor, pickerParts, swatchGrid } from "./colorPickerLayout";
import { controlMinimumBox } from "./controlMinimums";

interface Case {
  name: string;
  element: Partial<UIElement>;
  box: [number, number] | null;
  parts: [boolean, boolean, number];
  wide: boolean;
  grid: [number, number];
  floor: [number, number];
}

// Read off disk rather than imported: the cases live outside this Vite
// project, and vitest runs with openavc/web/programmer as the cwd.
const { cases }: { cases: Case[] } = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/color_picker_layout_cases.json"), "utf-8"),
);

describe("a Color Picker's layout", () => {
  it.each(cases)("$name", ({ element, box, parts, wide, grid, floor }) => {
    const el = { id: "c", type: "color_picker", ...element } as UIElement;
    const boxPx = box ? { width: box[0], height: box[1] } : undefined;
    const drawn = pickerParts(el);
    expect([drawn.area, drawn.brightness, drawn.swatches]).toEqual(parts);
    expect(isWide(boxPx)).toBe(wide);
    expect(swatchGrid(drawn, wide)).toEqual(grid);
    expect(pickerFloor(drawn, wide)).toEqual(floor);
    expect(controlMinimumBox(el, undefined, "landscape", boxPx)).toMatchObject({ widthPx: floor[0], heightPx: floor[1] });
  });
});
