/**
 * Text read against what a driver declares for it, the way the server's gates
 * read it (openavc/drivers/param_validation.py): the value a `values` list
 * names by its value or its label (`_resolve_enum_param_value`), and a format
 * matched whole (`_check_format`). The setting reader (`settingValue.ts`) and
 * the command parameter check (`paramValidation.ts`) both ask these; each
 * decides on its own what text it hands over and what a miss means.
 *
 * A format is read as JavaScript reads it. Where Python reads one differently
 * (`\w` and `\d` also take other scripts' letters and digits), the server's
 * answer is the one that holds.
 */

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
export function choiceNamed(values: unknown[], text: string): string | undefined {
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
export function matchesWhole(format: string, text: string): boolean {
  let whole: RegExp;
  try {
    new RegExp(format);
    whole = new RegExp(`^(?:${format})$`);
  } catch {
    return true;
  }
  return whole.test(text);
}
