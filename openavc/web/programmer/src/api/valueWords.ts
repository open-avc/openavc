/**
 * The words a value is written in, and the number a reading is read as:
 * openavc/core/value_words.py's two readers, below both the monitor rule
 * (monitorHelpers.ts) and the comparison (conditionEval.ts), which import
 * them from here, since the monitor rule asks the comparison.
 */

/** A value's words, as `value_words` spells them: JavaScript's own `String`,
 *  which the Python side copies (1.0 is "1"). */
export function valueWords(value: unknown): string {
  return String(value);
}

/** What counts as a number when a range is compared against a reading.
 *  Deliberately narrower than `Number()`, and pinned to the same spelling
 *  Python's `as_number` uses — otherwise "0x10" is 16 on one side and not a
 *  number on the other. */
const NUMERIC_RE = /^[+-]?(\d+(?:\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;

/** The reading as a number, or null when a range cannot address it.
 *  A boolean is not a number here: `Number(true)` is 1, and without this a
 *  range would quietly start judging an unrelated boolean. Nor is an infinity
 *  or NaN, written as a number or spelled ("1e400"). */
export function asNumber(value: unknown): number | null {
  if (typeof value === "boolean") return null;
  const number = typeof value === "number" ? value
    : typeof value === "string" && NUMERIC_RE.test(value.trim()) ? Number(value.trim())
    : null;
  return number !== null && Number.isFinite(number) ? number : null;
}
