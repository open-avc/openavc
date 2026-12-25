/**
 * A color a driver declares (`color_form`), as the Programmer reads it.
 *
 * A color is a `#RRGGBB` code everywhere in a project. The server puts it in
 * the form the device takes when the command runs (drivers/color_forms.py), so
 * nothing here converts one to be sent: this only says which parameters and
 * readings are colors, and reads a written color back to draw it.
 */

import { COLOR_TEXT_FORMS } from "../../api/types";

interface Declared {
  color_form?: string;
}

const CODE = /^#?([0-9a-f]{6})$/i;
const LEVELS = /^(\d{1,3}),(\d{1,3}),(\d{1,3})$/;

/** Whether the text is a `#RRGGBB` code, which any parameter that declares a color takes. */
export function isColorCode(text: string): boolean {
  return text.startsWith("#") && CODE.test(text);
}

/** Whether the parameter takes the text as a color, whatever its type. */
export function takesAsColor(def: Declared, text: string): boolean {
  return def.color_form !== undefined && isColorCode(text);
}

/** Whether one value holds the whole color, not one part of it. */
export function holdsWholeColor(def: Declared): boolean {
  return def.color_form !== undefined && def.color_form in COLOR_TEXT_FORMS;
}

/** A whole color written in any of the text forms, as its code; undefined for anything else. */
export function colorCodeOf(text: string): string | undefined {
  const code = CODE.exec(text.trim());
  if (code) return `#${code[1].toUpperCase()}`;
  const levels = LEVELS.exec(text.trim())?.slice(1).map(Number);
  if (!levels || levels.some((level) => level > 255)) return undefined;
  return `#${levels.map((level) => level.toString(16).padStart(2, "0")).join("").toUpperCase()}`;
}
