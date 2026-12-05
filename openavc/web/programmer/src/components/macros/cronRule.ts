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
type Item = string | number;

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
// Each field's names, as a name's index from its number.
const NAMES = new Map([[MONTH, ["", ...MONTH_NAMES]], [DOW, DOW_NAMES]]);
const DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

// croniter's low-value aliases, by the cron's field count: weekday 7 reads as
// Sunday in a five-field cron, and day 0 as the 1st in a six-field one.
const LOW_ALIASES = new Map([
  [5, { index: DOW, from: 7, to: 0 }],
  [6, { index: DAY, from: 0, to: 1 }],
]);

const QUESTION_FIELDS = new Set([DAY, DOW]);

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
const STAR_STEP = /^\*(\/.+)$/;
const START_STEP = /^(.+)\/(.+)$/;
const DIGITS = /^\d+$/;

/** One field read: its values, and the nth weekdays a day-of-week names. */
interface FieldValues {
  values: CronValue[];
  nth: Map<CronValue, Set<Nth>>;
}

/** Where a field sits: its index, and how many fields the cron has. */
interface FieldSpot {
  index: number;
  count: number;
}

/** A range item's two ends and its step (22-2/1). */
interface Span {
  low: number;
  high: number;
  step: number;
}

class Unreadable extends Error {}

function refuse(): never {
  throw new Unreadable();
}

function numbersIn({ low, high, step }: Span): number[] {
  const out: number[] = [];
  for (let v = low; v <= high; v += step) out.push(v);
  return out;
}

/** Peel an nth-weekday item (mon#2, l5) down to its weekday. */
function peelNth(item: string): [string, Nth | null] {
  const groups = NTH_WEEKDAY.exec(item)?.groups;
  if (!groups) return [item, null];
  if (!groups.he) return [groups.last, "l"];
  const nth = Number(groups.last);
  if (nth < 1 || nth > 5) refuse();
  return [groups.he, nth];
}

/** A field's text before its items are read: an H field is refused, and ?
 *  (day of month or week only) reads as *. */
function fieldText(text: string, spot: FieldSpot): string {
  if (HASHED.test(text)) refuse();
  if (!text.includes("?")) return text;
  if (text !== "?" || !QUESTION_FIELDS.has(spot.index)) refuse();
  return "*";
}

/** Reads one field the way croniter does: item by item from the end, a range
 *  pushing the values it covers back to be read one by one. */
class FieldReader {
  private readonly out: FieldValues = { values: [], nth: new Map() };
  private readonly pending: Item[];
  private readonly min: number;
  private readonly max: number;

  constructor(
    private readonly spot: FieldSpot,
    text: string,
  ) {
    [this.min, this.max] = RANGES[spot.index];
    this.pending = fieldText(text, spot).split(",");
  }

  read(): FieldValues {
    while (this.pending.length) this.take(String(this.pending.pop()));
    return this.out;
  }

  private get isDay(): boolean {
    return this.spot.index === DAY;
  }

  private get isDow(): boolean {
    return this.spot.index === DOW;
  }

  private take(text: string): void {
    const [item, nth] = this.isDow ? peelNth(text) : [text, null];
    if (this.isDay && this.takeNearestWeekday(item)) return;
    const span = this.spanOf(item);
    if (span) this.queue(this.spanItems(span, nth));
    else this.addValue(this.singleValue(item), nth);
  }

  private queue(items: Item[]): void {
    for (const item of items) if (!this.pending.includes(item)) this.pending.push(item);
  }

  /** A nearest-weekday item (15W), which must stand alone in its field. */
  private takeNearestWeekday(item: string): boolean {
    const w = NEAREST_WEEKDAY.exec(item);
    if (!w) return false;
    const day = Number(w[1] ?? w[2]);
    if (day < 1 || day > 31) refuse();
    if (this.pending.length || this.out.values.length) refuse();
    this.out.values.push(day);
    return true;
  }

  /** A range or step item (1-5, mon-fri, 10/15, a star with a step), or
   *  null for a single value. */
  private spanOf(item: string): Span | null {
    const m =
      RANGE_ITEM.exec(item.replace(STAR_STEP, `${this.min}-${this.max}$1`)) ??
      RANGE_ITEM.exec(item.replace(START_STEP, `$1-${this.max}/$2`));
    if (!m) return null;
    const high = this.isDay && m[2] === "l" ? "31" : m[2];
    const span = { low: this.band(m[1]), high: this.band(high), step: Number(m[4] ?? "1") };
    if (Math.max(span.low, span.high) > this.max) refuse();
    return span;
  }

  private band(text: string): number {
    const read = DIGITS.test(text) ? text : String(this.fromName(text));
    if (!DIGITS.test(read)) refuse();
    return this.alias(Number(read)) as number;
  }

  /** The values a range covers, wrapping past the field's end when it runs
   *  backwards (22-2 in the hour field). */
  private spanValues(span: Span): number[] {
    const { low, high, step } = span;
    if (step === 0) refuse();
    if (low === high) return numbersIn({ low: this.min, high: this.max, step });
    if (low < high) return numbersIn(span);
    const first = numbersIn({ low, high: this.max, step });
    return first.concat(numbersIn({ low: this.min + this.wrapSkip(first, step), high, step }));
  }

  /** croniter's skip at the start of a wrapped range's second half. */
  private wrapSkip(first: number[], step: number): number {
    if (!first.length) return 0;
    const pos = first[first.length - 1] - this.min;
    if (pos < 0) refuse();
    const already = this.max - this.min - pos;
    const wraps = pos + step > this.max - this.min + 1;
    return wraps && already < step ? step - already : 0;
  }

  private spanItems(span: Span, nth: Nth | null): Item[] {
    const values = this.spanValues(span);
    if (typeof nth !== "number") return values;
    return values.map((v) => `${v}#${nth}`);
  }

  /** A single value (5, mon, L, *), checked against the field's range. */
  private singleValue(item: string): CronValue {
    const text = item.replace(START_STEP, `$1-${this.max}/$2`);
    if (text.startsWith("-")) refuse();
    const value = this.alias(this.literal(text));
    if (typeof value === "number" && this.outside(value)) refuse();
    return value;
  }

  private literal(text: string): CronValue {
    if (text === "*") return "*";
    return DIGITS.test(text) ? Number(text) : this.fromName(text);
  }

  private outside(value: number): boolean {
    return value < this.min || value > this.max;
  }

  /** A name to its number: a month or weekday name, or L in the day field. */
  private fromName(key: string): number | "l" {
    if (this.isDay && key === "l") return "l";
    const i = (NAMES.get(this.spot.index) ?? []).indexOf(key);
    if (i < 0) refuse();
    return i;
  }

  private alias(value: CronValue): CronValue {
    const rule = LOW_ALIASES.get(this.spot.count);
    if (rule?.index !== this.spot.index) return value;
    return value === rule.from ? rule.to : value;
  }

  private addValue(value: CronValue, nth: Nth | null): void {
    this.out.values.push(value);
    if (nth === null) return;
    const seen = this.out.nth.get(value) ?? new Set<Nth>();
    seen.add(nth);
    this.out.nth.set(value, seen);
  }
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
  return [...new Set(values)].filter((v): v is number => typeof v === "number");
}

function isOnly(values: CronValue[], only: CronValue): boolean {
  return new Set(values).size === 1 && values[0] === only;
}

/** The longest of the months named: February has 29 days unless every year
 *  named is a common year. */
function longestMonth(months: number[], years: number[]): number {
  const leap = !years.length || years.some(isLeap);
  return Math.max(...months.map((m) => (m === 2 && leap ? 29 : DAYS_IN_MONTH[m - 1])));
}

/** False when every day named is one no month named has (February 31). */
function datesCanCome(read: FieldValues[]): boolean {
  const days = read[DAY].values;
  if (isOnly(days, "*") || isOnly(days, "l")) return true;
  const months = read[MONTH].values;
  if (isOnly(months, "*")) return true;
  const dayNumbers = onlyNumbers(days);
  const monthNumbers = onlyNumbers(months);
  if (!dayNumbers.length || !monthNumbers.length) return true;
  const years = read.length > YEAR ? onlyNumbers(read[YEAR].values) : [];
  return Math.min(...dayNumbers) <= longestMonth(monthNumbers, years);
}

/** The cron's fields, or null when it has not five, six or seven. */
function cronFields(cron: string): string[] | null {
  const lower = cron.toLowerCase();
  const fields = (ALIASES.get(lower) ?? lower).trim().split(/\s+/).filter(Boolean);
  return fields.length >= 5 && fields.length <= 7 ? fields : null;
}

/** Every field read, or null when croniter cannot read one. */
function readFields(fields: string[]): FieldValues[] | null {
  try {
    return fields.map((text, index) => new FieldReader({ index, count: fields.length }, text).read());
  } catch (err) {
    if (err instanceof Unreadable) return null;
    throw err;
  }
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
  const read = fields && readFields(fields);
  if (!read || !nthMixFits(read[DOW])) return "unreadable";
  return datesCanCome(read) ? null : "never_due";
}

/** True when the scheduler runs this cron. */
export function isValidCron(cron: string): boolean {
  return cronFault(cron) === null;
}
