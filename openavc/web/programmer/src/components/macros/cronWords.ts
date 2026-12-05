/**
 * The sentence for a schedule, under the schedule editor and on its trigger
 * card. It says only what the cron says: a cron it cannot put in words (a
 * month, a range of hours, a step, a day of the month and a day of the week
 * together, which run on either) is shown as written.
 */

const ALIAS_FORMS = new Map([
  ["@midnight", "0 0 * * *"],
  ["@hourly", "0 * * * *"],
  ["@daily", "0 0 * * *"],
  ["@weekly", "0 0 * * 0"],
  ["@monthly", "0 0 1 * *"],
  ["@yearly", "0 0 1 1 *"],
  ["@annually", "0 0 1 1 *"],
]);

const DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const LONG_DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const NTH_WORDS = ["", "first", "second", "third", "fourth", "fifth"];

const PLAIN_NUMBER = /^\d+$/;
const NTH_WEEKDAY = /^([0-7])#([1-5])$/;

function isAny(field: string): boolean {
  return field === "*" || field === "?";
}

/** 1st, 2nd, 3rd, 4th, 11th, 22nd. */
function ordinal(n: number): string {
  const teen = n % 100 >= 11 && n % 100 <= 13;
  const suffix = teen ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th";
  return `${n}${suffix}`;
}

/** The days of the week a day-of-week field names, or null when it is not
 *  a plain list of weekday numbers. */
function weekdayWords(dow: string): string | null {
  if (isAny(dow)) return "Every day";
  if (dow === "1-5") return "Weekdays";
  if (dow === "0,6" || dow === "6,0") return "Weekends";
  const nth = NTH_WEEKDAY.exec(dow);
  if (nth) return `The ${NTH_WORDS[Number(nth[2])]} ${LONG_DAY_NAMES[Number(nth[1])]} of every month`;
  const days = dow.split(",");
  if (!days.every((d) => PLAIN_NUMBER.test(d) && Number(d) <= 7)) return null;
  return days.map((d) => DAY_NAMES[Number(d)]).join(", ");
}

/** The day of the month a day-of-month field names, or null for anything
 *  but one day or L. */
function monthDayWords(dom: string): string | null {
  if (dom.toLowerCase() === "l") return "The last day of every month";
  if (!PLAIN_NUMBER.test(dom)) return null;
  const day = Number(dom);
  if (day < 1 || day > 31) return null;
  return `The ${ordinal(day)} of every month`;
}

/** The days a schedule runs on, or null when the sentence would say less
 *  than the cron does. A cron that sets both runs on either. */
function dayWords(dom: string, dow: string): string | null {
  if (isAny(dom)) return weekdayWords(dow);
  return isAny(dow) ? monthDayWords(dom) : null;
}

function clockTime(min: string, hour: string): string | null {
  if (!PLAIN_NUMBER.test(min) || !PLAIN_NUMBER.test(hour)) return null;
  return `${hour.padStart(2, "0")}:${min.padStart(2, "0")}`;
}

function isEveryHour([min, hour, dom, , dow]: string[]): boolean {
  if (min !== "0" || hour !== "*") return false;
  return isAny(dom) && isAny(dow);
}

/** The sentence for a five-field cron, or null when the cron says more. */
function sentence(parts: string[]): string | null {
  if (parts.length !== 5 || !isAny(parts[3])) return null;
  if (isEveryHour(parts)) return "Every hour";
  const days = dayWords(parts[2], parts[4]);
  const time = clockTime(parts[0], parts[1]);
  return days && time ? `${days} at ${time}` : null;
}

/** Human-readable summary of a cron expression. */
export function describeCron(cron: string): string {
  if (!cron) return "No schedule";
  return sentence((ALIAS_FORMS.get(cron.toLowerCase()) ?? cron).split(/\s+/)) ?? cron;
}
