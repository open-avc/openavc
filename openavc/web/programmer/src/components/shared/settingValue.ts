/**
 * A device setting's box, what it starts with: `settingStartText`. A list,
 * which always shows an option, starts on the option it shows, so that is what
 * is written when nobody touches it. The Device Setup dialog and the device
 * page's Device Settings both ask it.
 */
import { readTruth } from "../../api/conditionEval";
import { normalizeOptionList } from "./paramOptions";

/** What a setting declares about its value. Either declaration shape fits:
 *  the one a driver file holds and the one the device's settings answer
 *  serves. */
export interface SettingRule {
  type?: string | null;
  min?: unknown;
  max?: unknown;
  regex?: unknown;
  pattern?: unknown;
  values?: unknown;
}

/**
 * The text a setting's box starts with for `value` (the device's value, else
 * the default). A Yes / No starts on "true" or "false", No when the value is
 * neither; a choice on the option the value names by its value or its label,
 * else the first. Anything else starts on the value's text, blank for none.
 */
export function settingStartText(def: SettingRule | null | undefined, value: unknown): string {
  const type = def?.type ?? "string";
  if (type === "boolean") return readTruth(value) ? "true" : "false";
  const text = value === null || value === undefined ? "" : String(value);
  if (type !== "enum" || !Array.isArray(def?.values)) return text;
  const options = normalizeOptionList(def.values);
  const shown = options.find((o) => o.value === text) ?? options.find((o) => o.label === text) ?? options[0];
  return shown ? shown.value : text;
}
