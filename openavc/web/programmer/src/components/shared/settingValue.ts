/**
 * A device setting's value as a person enters it, read the way the server's
 * gate reads it (`validate_device_setting_value` in
 * openavc/drivers/param_validation.py): what is written, or what to enter
 * instead. The Device Setup dialog and the device page's Device Settings both
 * ask `readSettingValue`, so a value is refused, or turned into what is sent,
 * the same way on each and on the server.
 *
 *   - Yes / No: the words that mean true and false (`readTruth`).
 *   - A number type: a usable number (`usableNumber`), whole for an integer,
 *     inside its `min` and `max`.
 *   - Anything else, trimmed: with a `values` list, one of its values or
 *     labels, written as the value; else matching its `regex` (or `pattern`)
 *     in full, a blank skipping the check.
 *
 * A refusal says what to enter and never repeats what was typed, so a login
 * typed into a password box stays off the screen. A format is read as
 * JavaScript reads it; where Python reads one differently (`\w` and `\d` also
 * take other scripts' letters and digits, and a format JavaScript cannot read
 * is not checked here), the server's answer is the one that holds. Python also
 * writes a whole float or a boolean in a `values` list differently (`1.0`,
 * `True`), so the server judges such a list.
 *
 * `settingStartText` is what a setting's box starts with, so that a list,
 * which always shows an option, writes the option it shows.
 *
 * tests/fixtures/setting_value_cases.json holds this to the server:
 * settingValue.test.ts and tests/test_setting_value_cases.py run every row.
 */
import { readTruth } from "../../api/conditionEval";
import { normalizeOptionList } from "./paramOptions";
import { usableNumber } from "./usableNumber";
import { isNumericType } from "./valueTypeTraits";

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

export type SettingValueReading = { ok: true; value: unknown } | { ok: false; error: string };

type Refusal = { ok: false; error: string };

/** The value written for `typed` under `def`, or what to enter instead. */
export function readSettingValue(def: SettingRule | null | undefined, typed: string): SettingValueReading {
  if (!isRule(def)) return { ok: true, value: typed };
  const type = def.type ?? "string";
  if (type === "boolean") return flagReading(readTruth(typed));
  if (isNumericType(type)) return numberReading(def, type === "integer", usableNumber(typed));
  return textReading(def, typed.trim());
}

function isRule(def: unknown): def is SettingRule {
  return typeof def === "object" && def !== null;
}

function flagReading(flag: boolean | null): SettingValueReading {
  return flag === null ? { ok: false, error: "Choose Yes or No." } : { ok: true, value: flag };
}

function numberReading(def: SettingRule, whole: boolean, number: number | null): SettingValueReading {
  if (!ofItsType(number, whole)) return { ok: false, error: whole ? "Enter a whole number." : "Enter a number." };
  return rangeRefusal(def, number) ?? { ok: true, value: number };
}

/** Whether `number` is a number, and a whole one when `whole`. */
function ofItsType(number: number | null, whole: boolean): number is number {
  if (number === null) return false;
  return !whole || Number.isInteger(number);
}

/** What to enter instead of a number outside the declared `min` and `max`;
 *  null inside them. A bound that is not a number is no bound. */
function rangeRefusal(def: SettingRule, number: number): Refusal | null {
  if (typeof def.min === "number" && number < def.min) return { ok: false, error: `Must be at least ${def.min}.` };
  if (typeof def.max === "number" && number > def.max) return { ok: false, error: `Must be at most ${def.max}.` };
  return null;
}

function textReading(def: SettingRule, text: string): SettingValueReading {
  const values = declaredValues(def);
  if (values) return choiceReading(values, text);
  return formatRefusal(def, text) ?? { ok: true, value: text };
}

/** The setting's values list, or null when it declares none. */
function declaredValues(def: SettingRule): unknown[] | null {
  if (!Array.isArray(def.values)) return null;
  return def.values.length > 0 ? def.values : null;
}

function choiceReading(values: unknown[], text: string): SettingValueReading {
  const chosen = choiceNamed(values, text);
  if (chosen !== undefined) return { ok: true, value: chosen };
  const names = normalizeOptionList(values).map((o) => o.label);
  return { ok: false, error: `Enter one of: ${names.join(", ")}.` };
}

/** What to enter instead of text its declared format (`regex`, else
 *  `pattern`) does not match in full; null when it matches, is blank, or
 *  declares none. */
function formatRefusal(def: SettingRule, text: string): Refusal | null {
  const format = def.regex || def.pattern;
  if (typeof format !== "string" || text === "") return null;
  return matchesWhole(format, text) ? null : { ok: false, error: `Doesn't match the required format (${format}).` };
}

type Choice = { value: string; label?: string };
type Pair = { value?: unknown; label?: unknown };

/** One entry of a values list: a bare value, or a {value, label} pair. An
 *  entry with no value is no choice. */
function choiceOf(entry: unknown): Choice | null {
  if (!isPair(entry)) return { value: String(entry) };
  if (entry.value === null || entry.value === undefined) return null;
  return { value: String(entry.value), label: labelOf(entry.label) };
}

function isPair(entry: unknown): entry is Pair {
  return typeof entry === "object" && entry !== null && !Array.isArray(entry);
}

function labelOf(label: unknown): string | undefined {
  return typeof label === "string" && label !== "" ? label : undefined;
}

/** The value `text` names in a values list: a value it spells, else the
 *  first entry whose label it spells; undefined when it names none. */
function choiceNamed(values: unknown[], text: string): string | undefined {
  let byLabel: string | undefined;
  for (const entry of values) {
    const choice = choiceOf(entry);
    if (!choice) continue;
    if (choice.value === text) return choice.value;
    if (byLabel === undefined && choice.label === text) byLabel = choice.value;
  }
  return byLabel;
}

/** Whether `text` matches `format` from its first character to its last. A
 *  format that does not compile refuses nothing. */
function matchesWhole(format: string, text: string): boolean {
  let whole: RegExp;
  try {
    new RegExp(format);
    whole = new RegExp(`^(?:${format})$`);
  } catch {
    return true;
  }
  return whole.test(text);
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
  const text = startingText(value);
  const values = type === "enum" && isRule(def) ? declaredValues(def) : null;
  return values ? shownChoice(values, text) : text;
}

/** A value's text in a box: blank for none. */
function startingText(value: unknown): string {
  return value === null || value === undefined ? "" : String(value);
}

/** The option a choice's list shows for `text`: the one it names by its
 *  value or its label, else the first. */
function shownChoice(values: unknown[], text: string): string {
  const options = normalizeOptionList(values);
  const shown = options.find((o) => o.value === text) ?? options.find((o) => o.label === text) ?? options[0];
  return shown ? shown.value : text;
}
