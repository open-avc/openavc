import { readTruth } from "../../api/conditionEval";
import type { ActionParam, DriverParamDef } from "../../api/types";
import { takesAsColor } from "./colorForms";
import { choiceNamed, matchesWhole } from "./declaredText";
import { isSavedParam } from "./savedParams";
import { usableNumber } from "./usableNumber";
import { isNumericType } from "./valueTypeTraits";

/** Either param-schema shape — the authoring surfaces use both. */
type ParamLike = Partial<DriverParamDef> & Partial<ActionParam>;

/**
 * Validate a single command/action param value against its declared schema,
 * the way the runtime gate reads it (`normalize_and_validate_command_params`
 * in openavc/drivers/param_validation.py). Returns a short, user-facing error
 * string, or null when the value is acceptable (or can't be checked here).
 *
 *   - The text is trimmed first, unless the param declares `trim: false`,
 *     whose edge spaces are part of the value and are checked with it.
 *   - A number type: a usable number (`usableNumber`, the text Python's
 *     `float()` reads, so `1_000` is a thousand and `0x10` is not a number),
 *     whole for an integer, inside its `min` and `max`.
 *   - Anything else with a `pattern`: matched whole, after a label from its
 *     `values` list is read as its value.
 *   - A boolean: a word or number that means true or false (`readTruth`), or
 *     one its own `map` or `values` holds.
 *   - A param that declares a color (`color_form`): also a `#RRGGBB` code, which
 *     the server puts in the form the param takes.
 *
 * Deliberately skipped (returns null):
 *   - a dynamic `$var/$state` reference — the runtime resolves it, so the
 *     literal text can't be checked at authoring time;
 *   - a value saved on this system, checked when it is sent;
 *   - a blank value — a missing *required* field is reported separately by
 *     `paramLeftBlank`, and an empty optional is fine;
 *   - a line break in a value placed inside a longer line: only the driver's
 *     `send` says whether the value is the whole line, so the server refuses
 *     it when it is sent.
 *
 * This is an aid only — it never becomes the gate. The runtime re-validates
 * every value regardless of what the client sent; this just catches mistakes
 * before the user sends or saves. The trim is JavaScript's, which takes a
 * slightly different set of spaces than Python's; the server's holds.
 *
 * tests/fixtures/param_value_cases.json holds this to the server:
 * paramValidation.test.ts and tests/test_param_value_cases.py run every row.
 */
export function validateParam(def: ParamLike, value: string): string | null {
  if (typeof value !== "string") return null;
  if (value.startsWith("$")) return null; // dynamic ref — resolved at runtime
  if (isSavedParam(value)) return null; // a value saved on this system, checked when sent
  const text = checkedText(def, value);
  if (text === "" || takesAsColor(def, text)) return null;
  if (isNumericType(def.type)) return numberRefusal(def, def.type === "integer", usableNumber(text));
  return formatRefusal(def, text) ?? flagRefusal(def, text);
}

/** What to enter instead of text that means neither true nor false, on a
 *  boolean param; null for a word the param's own `map` or `values` holds. */
function flagRefusal(def: ParamLike, text: string): string | null {
  if (def.type !== "boolean" || readTruth(text) !== null) return null;
  const mapped = Object.entries(def.map ?? {}).flat().map(String);
  const values = Array.isArray(def.values) ? (def.values as unknown[]) : [];
  return mapped.includes(text) || choiceNamed(values, text) !== undefined ? null : "Must be true or false.";
}

/** The text a param's check reads: trimmed, unless it declares `trim: false`.
 *  Only `false` itself keeps the spaces, as on the server. */
function checkedText(def: ParamLike, value: string): string {
  return def.trim === false ? value : value.trim();
}

/** What to enter instead of `number`: not one, not whole for an integer, or
 *  outside the declared `min` and `max`; null when it will do. */
function numberRefusal(def: ParamLike, whole: boolean, number: number | null): string | null {
  if (!ofItsType(number, whole)) return whole ? "Must be a whole number." : "Must be a number.";
  return rangeRefusal(def, number);
}

/** Whether `number` is a number, and a whole one when `whole`. */
function ofItsType(number: number | null, whole: boolean): number is number {
  if (number === null) return false;
  return !whole || Number.isInteger(number);
}

/** What to enter instead of a number outside the declared `min` and `max`;
 *  null inside them. A bound that is not a number is no bound. */
function rangeRefusal(def: ParamLike, number: number): string | null {
  if (typeof def.min === "number" && number < def.min) return `Must be at least ${def.min}.`;
  if (typeof def.max === "number" && number > def.max) return `Must be at most ${def.max}.`;
  return null;
}

/** The refusal for text its `pattern` does not match whole. A label from
 *  the param's `values` list is read as its value first; text naming no
 *  entry is checked as typed. */
function formatRefusal(def: ParamLike, text: string): string | null {
  if (typeof def.pattern !== "string" || def.pattern === "") return null;
  const values = Array.isArray(def.values) ? (def.values as unknown[]) : [];
  const wire = choiceNamed(values, text) ?? text;
  return matchesWhole(def.pattern, wire) ? null : "Value doesn't match the required format.";
}

/**
 * True when any param's current value fails `validateParam` — for disabling a
 * send/save button on a dialog surface. The per-param inline error (rendered by
 * ParamInput) tells the user *which* one; this aggregate just gates the action.
 */
export function hasInvalidParams(
  params: Record<string, ParamLike>,
  values: Record<string, string>,
): boolean {
  return Object.keys(params).some(
    (k) => validateParam(params[k], values[k] ?? "") !== null,
  );
}

/**
 * Whether a param's box is left blank: nothing in it once it is trimmed, or,
 * for a param declaring `trim: false`, nothing in it at all, since its spaces
 * are a value. A required param left blank is not filled in.
 *
 * The form is stricter than the server here on purpose, for free text only:
 * the server takes a blank string as a value (a driver may offer clearing a
 * name by sending an empty one), but a form cannot tell a blank somebody meant
 * from a blank somebody left, so a required text box that looks empty holds
 * the send.
 */
export function paramLeftBlank(def: ParamLike | undefined, value: string): boolean {
  return checkedText(def ?? {}, value) === "";
}

/**
 * True when a param declaring `required` has been left blank (`paramLeftBlank`).
 *
 * Separate from `hasInvalidParams` because `validateParam` deliberately passes
 * an empty value (it can't tell an optional left blank from a required one).
 * The Quick Action strip and the setup wizard ask the same question through
 * `hasMissingRequired` (actionParamFields), which leaves a file to its picker.
 */
export function hasMissingRequiredParams(
  params: Record<string, ParamLike>,
  values: Record<string, string>,
): boolean {
  return Object.keys(params).some(
    (k) => params[k]?.required && paramLeftBlank(params[k], values[k] ?? ""),
  );
}
