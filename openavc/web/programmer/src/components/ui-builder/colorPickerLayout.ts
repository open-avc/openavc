/**
 * The Color Picker's layout: which parts one draws, how its swatches are laid
 * out, and the smallest box that holds them.
 *
 * Mirrors openavc/ui/color_picker.py, which says why each rule is what it is;
 * its numbers are the generated `COLOR_PICKER`. tests/test_color_picker_layout.py
 * runs that module, the panel's copy and this one over the same cases.
 */

import { COLOR_PICKER } from "../../api/projectValues.gen";
import type { UIElement } from "../../api/types";

/** What one Color Picker draws under its header. */
export interface PickerParts {
  area: boolean;
  brightness: boolean;
  /** How many, 0 for a picker that draws none. */
  swatches: number;
}

/** The colors a picker offers: the ones written, or the ones it draws with none written. */
export function swatchesOf(element: Pick<UIElement, "swatches">): readonly string[] {
  return Array.isArray(element.swatches) ? element.swatches : COLOR_PICKER.default_swatches;
}

/** The parts this picker draws. One with neither swatches nor a color area draws the color area. */
export function pickerParts(element: UIElement): PickerParts {
  const swatches = element.show_swatches === false ? 0 : swatchesOf(element).length;
  return {
    area: element.show_color_area !== false || !swatches,
    brightness: element.show_brightness === true,
    swatches,
  };
}

/** How many columns and rows the swatches are drawn in, in a wide box or any other. */
export function swatchGrid(parts: PickerParts, wide: boolean): [number, number] {
  if (!parts.swatches) return [0, 0];
  const lines = parts.swatches <= COLOR_PICKER.one_line_of ? 1 : 2;
  const along = Math.ceil(parts.swatches / lines);
  return parts.area !== wide ? [along, lines] : [lines, along];
}

/** Whether a box this size (padding included) is drawn as a wide one. */
export function isWide(boxPx: { width: number; height: number } | undefined): boolean {
  if (!boxPx) return false;
  const width = boxPx.width - COLOR_PICKER.padding_width_px;
  const height = boxPx.height - COLOR_PICKER.padding_height_px;
  return height > 0 && width / height >= COLOR_PICKER.wide_from;
}

/** The length of `count` parts of `size` in a line, with the gaps between them. */
function run(count: number, size: number): number {
  return count * size + Math.max(count - 1, 0) * COLOR_PICKER.gap_px;
}

/** The size in px of parts drawn one over another, with the gaps between them. */
function stacked(body: [number, number][]): [number, number] {
  return [
    Math.max(...body.map(([across]) => across)),
    body.reduce((sum, [, down]) => sum + down, 0) + COLOR_PICKER.gap_px * (body.length - 1),
  ];
}

/** The smallest box, width and height in px, that holds these parts in a box of this shape. */
export function pickerFloor(parts: PickerParts, wide: boolean): [number, number] {
  const { area_px, bar_px, gap_px, swatch_px, wide_from } = COLOR_PICKER;
  const [columns, rows] = swatchGrid(parts, wide);
  const grid: [number, number] = [run(columns, swatch_px), run(rows, swatch_px)];
  const beside = wide && parts.area && parts.swatches > 0;
  const drawn: [boolean, [number, number]][] = [
    [parts.area, [area_px, area_px]],
    [parts.brightness, [0, bar_px]],
    [parts.swatches > 0 && !beside, grid],
  ];
  let [width, height] = stacked(drawn.filter(([shown]) => shown).map(([, size]) => size));
  if (beside) {
    width += gap_px + grid[0];
    height = Math.max(height, grid[1]);
  }
  height += COLOR_PICKER.header_height_px + gap_px;
  width = Math.max(width, COLOR_PICKER.header_width_px, wide ? height * wide_from : 0);
  return [width + COLOR_PICKER.padding_width_px, height + COLOR_PICKER.padding_height_px];
}
