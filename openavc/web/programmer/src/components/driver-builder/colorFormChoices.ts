/** What the Driver Builder offers for a color (`color_form`): the ways a
 *  device writes a whole color, each with orange written that way, and the
 *  parts a command may take one in. No React. */

import {
  COLOR_CHART_FORMS,
  COLOR_LEVEL_FORMS,
  COLOR_TEXT_FORMS,
  type DriverParamDef,
} from "../../api/types";
import { isNumericType, isRealType } from "../shared/valueTypeTraits";

export type ColorForm = NonNullable<DriverParamDef["color_form"]>;

export interface ColorChoice {
  value: ColorForm;
  label: string;
}

const LABELS: Record<ColorForm, string> = {
  code: `Color code, ${COLOR_TEXT_FORMS.code}`,
  hex: `Color code with no #, ${COLOR_TEXT_FORMS.hex}`,
  rgb: `Red, green, blue, ${COLOR_TEXT_FORMS.rgb}`,
  red: "Red",
  green: "Green",
  blue: "Blue",
  hue: "Hue",
  saturation: "Saturation",
  brightness: "Brightness",
  cie_x: "CIE x",
  cie_y: "CIE y",
};

const choices = (forms: readonly ColorForm[]): ColorChoice[] =>
  forms.map((value) => ({ value, label: LABELS[value] }));

/** A whole color as text: every form a state variable may declare. */
export const WHOLE_COLORS = choices(Object.keys(COLOR_TEXT_FORMS) as ColorForm[]);
const LEVELS = choices(COLOR_LEVEL_FORMS);
const LEVELS_AND_CHART = choices([...COLOR_LEVEL_FORMS, ...COLOR_CHART_FORMS]);

/** The forms a command parameter of this type may declare; none for a type
 *  that cannot hold a color. */
export function paramColorChoices(type: string): ColorChoice[] {
  if (type === "string") return WHOLE_COLORS;
  if (isRealType(type)) return LEVELS_AND_CHART;
  return isNumericType(type) ? LEVELS : [];
}

/** The parameter's form, kept only when a parameter of `type` may declare it. */
export function colorFormFor(form: ColorForm | undefined, type: string): ColorForm | undefined {
  return paramColorChoices(type).some((choice) => choice.value === form) ? form : undefined;
}

/** What a level's own range must say, or undefined when it says it. */
export function colorRangeNeeded(def: Partial<DriverParamDef>): string | undefined {
  const isLevel = (COLOR_LEVEL_FORMS as readonly string[]).includes(def.color_form ?? "");
  const hasRange = [def.min, def.max].every((bound) => bound !== undefined);
  if (!isLevel || hasRange) return undefined;
  return "Set Min and Max to the lowest and highest level the device takes.";
}
