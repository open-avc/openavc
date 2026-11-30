/**
 * A value as a number the platform can use, or null: the Programmer's copy of
 * `usable_number` (openavc/drivers/usable_number.py), which the server's gates
 * read a command parameter and a device setting with.
 *
 * A number is usable when it is finite. Text is read the way Python's
 * `float()` reads it once trimmed: decimal digits with an optional sign,
 * point and exponent, and an underscore between two digits (`1_000`). So
 * `0x10`, `Infinity` and `12abc` are not numbers here, though `Number()` or
 * `parseInt()` read them. A boolean is not a number. The digits are ASCII:
 * `float()` also reads other scripts' digits, which no number box hands over.
 *
 * tests/fixtures/setting_value_cases.json holds it to the server through the
 * setting reader (settingValue.ts).
 */

const DIGITS = String.raw`\d(?:_?\d)*`;
const FLOAT_TEXT = new RegExp(
  String.raw`^[+-]?(?:${DIGITS}(?:\.(?:${DIGITS})?)?|\.${DIGITS})(?:[eE][+-]?${DIGITS})?$`,
);

export function usableNumber(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value !== "string") return null;
  const text = value.trim();
  if (!FLOAT_TEXT.test(text)) return null;
  const number = Number(text.replace(/_/g, ""));
  return Number.isFinite(number) ? number : null;
}
