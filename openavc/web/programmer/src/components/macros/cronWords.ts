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

/** The days a schedule runs on, or null when the sentence would say less
 *  than the cron does. */
function dayWords(dom: string, dow: string): string | null {
  if (isAny(dom)) return weekdayWords(dow);
  if (!isAny(dow)) return null;
  if (dom.toLowerCase() === "l") return "The last day of every month";
  const day = Number(dom);
  if (!PLAIN_NUMBER.test(dom) || day < 1 || day > 31) return null;
  return `The ${ordinal(day)} of every month`;
}

/** Human-readable summary of a cron expression. */
export function describeCron(cron: string): string {
  if (!cron) return "No schedule";
  const parts = (ALIAS_FORMS.get(cron.toLowerCase()) ?? cron).split(/\s+/);
  if (parts.length !== 5) return cron;
  const [min, hour, dom, month, dow] = parts;
  if (!isAny(month)) return cron;
  if (min === "0" && hour === "*" && isAny(dom) && isAny(dow)) return "Every hour";
  if (!PLAIN_NUMBER.test(min) || !PLAIN_NUMBER.test(hour)) return cron;
  const days = dayWords(dom, dow);
  if (!days) return cron;
  return `${days} at ${hour.padStart(2, "0")}:${min.padStart(2, "0")}`;
}
