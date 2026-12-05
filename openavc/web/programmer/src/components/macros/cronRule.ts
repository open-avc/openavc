/**
 * Whether the scheduler can run a schedule's cron, for the editor's warning.
 *
 * The server's rule is `cron_fault` in core/macro_validation.py, which asks
 * croniter, the library the scheduler reads schedules with. This is the same
 * reading written out: @-aliases, month and day names, L (last), W (nearest
 * weekday), # (nth weekday), ? and a sixth (seconds) and seventh (year) field.
 * A cron the scheduler cannot read, one naming a date that never comes
 * (February 31), and one with a random (R) field are each refused, with the
 * server's three reasons. Both sides run the corpus in
 * tests/fixtures/cron_cases.json.
 */

type CronValue = number | "*" | "l";
type Nth = number | "l";

const DAY = 2;
const MONTH = 3;
const DOW = 4;
const YEAR = 6;

// The lowest and highest value of each field, in croniter's order.
const RANGES: [number, number][] = [
  [0, 59], [0, 23], [1, 31], [1, 12], [0, 6], [0, 59], [1970, 2099],
];

// An alias is read only when it is the whole cron, as written.
const ALIASES = new Map([
  ["@midnight", "0 0 * * *"],
  ["@hourly", "0 * * * *"],
  ["@daily", "0 0 * * *"],
  ["@weekly", "0 0 * * 0"],
  ["@monthly", "0 0 1 * *"],
  ["@yearly", "0 0 1 1 *"],
  ["@annually", "0 0 1 1 *"],
]);

const MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const DOW_NAMES = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

const WEEKDAY_ALT = DOW_NAMES.join("|");
const MONTH_ALT = MONTH_NAMES.join("|");
// A day-of-week item that names its nth weekday (mon#2, 1#3) or the last
// one of the month (l5).
const NTH_WEEKDAY = new RegExp(
  `^(?:(?<he>(?:(?:${WEEKDAY_ALT})(?:-(?:${WEEKDAY_ALT}))?)|(?:(?:${MONTH_ALT})(?:-(?:${MONTH_ALT}))?)|\\w+)#|l)(?<last>\\d+)$`,
);
const NEAREST_WEEKDAY = /^(?:(\d+)w|w(\d+))$/;
const HASHED = /^h(\(\d+-\d+\))?(\/\d+)?$/;
// A random field (R, R(0-29), R/15): croniter picks its value again every
// time the scheduler builds the schedule, which is at every check.
const RANDOM_FIELD = /^r(\(\d+-\d+\))?(\/\d+)?$/i;
const RANGE_ITEM = /^([^-]+)-([^-/]+)(\/(\d+))?$/;
const DIGITS = /^\d+$/;

/** One field read: its values, and the nth weekdays a day-of-week names. */
interface FieldValues {
  values: CronValue[];
  nth: Map<CronValue, Set<Nth>>;
}

class Unreadable extends Error {}

function refuse(): never {
  throw new Unreadable();
}

function range(from: number, to: number, step: number): number[] {
  const out: number[] = [];
  for (let v = from; v <= to; v += step) out.push(v);
  return out;
}

/** A name to its number: a month or weekday name, or L in the day field. */
function fromName(field: number, key: string): number | "l" {
  if (field === DAY && key === "l") return "l";
  const names = field === MONTH ? MONTH_NAMES : field === DOW ? DOW_NAMES : [];
  const i = names.indexOf(key);
  if (i < 0) refuse();
  return field === MONTH ? i + 1 : i;
}

/** croniter's low-value aliases: day 0 reads as 1 in a six-field cron, and
 *  weekday 7 as Sunday in a five-field one. */
function alias(value: CronValue, field: number, length: number): CronValue {
  if (field === DAY && value === 0 && length === 6) return 1;
  if (field === DOW && value === 7 && length === 5) return 0;
  return value;
}

function bandNumber(field: number, band: string): number {
  const read = DIGITS.test(band) ? band : String(fromName(field, band));
  if (!DIGITS.test(read)) refuse();
  return Number(read);
}

/** The values a range covers, wrapping past the field's end when it runs
 *  backwards (22-2 in the hour field). */
function rangeValues(field: number, low: number, high: number, step: number): number[] {
  const [min, max] = RANGES[field];
  if (step === 0) refuse();
  if (low === high) return range(min, max, step);
  if (low < high) return range(low, high, step);
  const first = range(low, max, step);
  let skip = 0;
  if (first.length) {
    const pos = first[first.length - 1] - min;
    if (pos < 0) refuse();
    const already = max - min - pos;
    if (pos + step > max - min + 1 && already < step) skip = step - already;
  }
  return first.concat(range(min + skip, high, step));
}

/** A range or step item (1-5, mon-fri, 10/15, a star with a step) as the
 *  items it expands to, or null for a single value. */
function expandRange(field: number, item: string, length: number, nth: Nth | null): (string | number)[] | null {
  const [min, max] = RANGES[field];
  let m = RANGE_ITEM.exec(item.replace(/^\*(\/.+)$/, `${min}-${max}$1`));
  if (!m) m = RANGE_ITEM.exec(item.replace(/^(.+)\/(.+)$/, `$1-${max}/$2`));
  if (!m) return null;
  const highText = field === DAY && m[2] === "l" ? "31" : m[2];
  const low = alias(bandNumber(field, m[1]), field, length) as number;
  const high = alias(bandNumber(field, highText), field, length) as number;
  if (Math.max(low, high) > max) refuse();
  const values = rangeValues(field, low, high, Number(m[4] ?? "1"));
  return field === DOW && nth !== null && nth !== "l" ? values.map((v) => `${v}#${nth}`) : values;
}

/** A single value (5, mon, L, *), checked against the field's range. */
function singleValue(field: number, item: string, length: number): CronValue {
  const [min, max] = RANGES[field];
  const withStep = item.replace(/^(.+)\/(.+)$/, `$1-${max}/$2`);
  if (withStep.startsWith("-")) refuse();
  const read: CronValue = withStep === "*" ? "*" : DIGITS.test(withStep) ? Number(withStep) : fromName(field, withStep);
  const value = alias(read, field, length);
  if (typeof value === "number" && (value < min || value > max)) refuse();
  return value;
}

/** Peel an nth-weekday item (mon#2, l5) down to its weekday. */
function peelNth(item: string): [string, Nth | null] {
  const m = NTH_WEEKDAY.exec(item);
  if (!m?.groups) return [item, null];
  const { he, last } = m.groups;
  if (!he) return [last, "l"];
  const nth = Number(last);
  if (nth < 1 || nth > 5) refuse();
  return [he, nth];
}

function noteNth(out: FieldValues, value: CronValue, nth: Nth): void {
  const seen = out.nth.get(value) ?? new Set<Nth>();
  seen.add(nth);
  out.nth.set(value, seen);
}

/** A nearest-weekday item (15W), which must stand alone in its field. */
function nearestWeekday(item: string, pending: unknown[], out: FieldValues): boolean {
  const w = NEAREST_WEEKDAY.exec(item);
  if (!w) return false;
  const day = Number(w[1] ?? w[2]);
  if (day < 1 || day > 31 || pending.length || out.values.length) refuse();
  out.values.push(day);
  return true;
}

/** Read one field the way croniter does: item by item, from the end, a
 *  range pushing the values it covers back to be read one by one. */
function readField(text: string, field: number, length: number): FieldValues {
  if (HASHED.test(text)) refuse();
  let expr = text;
  if (expr.includes("?")) {
    if (expr !== "?" || (field !== DAY && field !== DOW)) refuse();
    expr = "*";
  }
  const pending: (string | number)[] = expr.split(",");
  const out: FieldValues = { values: [], nth: new Map() };
  while (pending.length) {
    let item = String(pending.pop());
    let nth: Nth | null = null;
    if (field === DOW) [item, nth] = peelNth(item);
    if (field === DAY && nearestWeekday(item, pending, out)) continue;
    const expanded = expandRange(field, item, length, nth);
    if (expanded) {
      for (const v of expanded) if (!pending.includes(v)) pending.push(v);
      continue;
    }
    const value = singleValue(field, item, length);
    out.values.push(value);
    if (field === DOW && nth !== null) noteNth(out, value, nth);
  }
  return out;
}

/** croniter refuses a day-of-week field that mixes plain weekdays with nth
 *  ones (1#1,2), unless it names all seven days. */
function nthMixFits(dow: FieldValues): boolean {
  if (!dow.nth.size) return true;
  const distinct = new Set(dow.values);
  const plain = [...distinct].filter((v) => v !== "*" && !dow.nth.has(v));
  return !plain.length || distinct.size === 7;
}

function isLeap(year: number): boolean {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

function onlyNumbers(values: CronValue[]): number[] {
  return values.filter((v): v is number => typeof v === "number");
}

/** False when every day named is one no month named has (February 31). */
function datesCanCome(fields: FieldValues[]): boolean {
  const days = [...new Set(fields[DAY].values)];
  const months = [...new Set(fields[MONTH].values)];
  const sole = (values: CronValue[], only: CronValue) => values.length === 1 && values[0] === only;
  if (sole(days, "*") || sole(days, "l") || sole(months, "*")) return true;
  const dayNumbers = onlyNumbers(days);
  const monthNumbers = onlyNumbers(months);
  if (!dayNumbers.length || !monthNumbers.length) return true;
  const years = fields.length > YEAR ? onlyNumbers(fields[YEAR].values) : [];
  const leap = !years.length || years.some(isLeap);
  const longest = Math.max(...monthNumbers.map((m) => (m === 2 && leap ? 29 : DAYS_IN_MONTH[m - 1])));
  return Math.min(...dayNumbers) <= longest;
}

/** The cron's fields, or null when it has not five, six or seven. */
function cronFields(cron: string): string[] | null {
  const lower = cron.toLowerCase();
  const fields = (ALIASES.get(lower) ?? lower).trim().split(/\s+/).filter(Boolean);
  return fields.length >= 5 && fields.length <= 7 ? fields : null;
}

export type CronFault = "unreadable" | "never_due" | "random";

/** What the editor says under a schedule the scheduler cannot run. */
export const CRON_FAULT_SENTENCES: Record<CronFault, string> = {
  unreadable:
    "The scheduler can't read this schedule, so the trigger never fires. Use five fields: minute, hour, day of month, month and day of week.",
  never_due: "This schedule names a date that never comes, such as February 31, so the trigger never fires.",
  random:
    "A random (R) field is picked again at every check, so this schedule fires at random times. Write the minute and hour as numbers.",
};

/** Why the scheduler cannot run this cron, or null when it can (the
 *  server's `cron_fault`). A random field is judged first. */
export function cronFault(cron: string): CronFault | null {
  if (cron.trim().split(/\s+/).some((field) => RANDOM_FIELD.test(field))) return "random";
  const fields = cronFields(cron);
  if (!fields) return "unreadable";
  let read: FieldValues[];
  try {
    read = fields.map((text, i) => readField(text, i, fields.length));
  } catch (err) {
    if (err instanceof Unreadable) return "unreadable";
    throw err;
  }
  if (!nthMixFits(read[DOW])) return "unreadable";
  return datesCanCome(read) ? null : "never_due";
}

/** True when the scheduler runs this cron. */
export function isValidCron(cron: string): boolean {
  return cronFault(cron) === null;
}
