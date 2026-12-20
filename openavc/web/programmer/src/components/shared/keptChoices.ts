/**
 * The values a choice list holds after an edit in the Driver Builder.
 *
 * An editor shows each choice as text, so an edit hands back text for every
 * row. A choice the author did not change keeps the value the file gave it:
 * a number stays a number, and a `true` that YAML read from a bare `on` stays
 * `true`, so the check still names it until the author types the device's
 * word. Turning every choice into text on any edit made `[true, false]` the
 * words "true" and "false" once one row was retyped, which pass the check and
 * send the wrong word. Each word typed is matched to an unchanged choice by
 * how it reads, wherever that choice sat, so removing or reordering rows
 * keeps the rest; a word that matches none is the text typed.
 */
export function keptChoices(previous: readonly unknown[] | undefined, words: readonly string[]): unknown[] {
  const unused = (previous ?? []).filter(isScalar);
  return words.map((word) => {
    const at = unused.findIndex((value) => String(value) === word);
    return at === -1 ? word : unused.splice(at, 1)[0];
  });
}

/** A choice's value: a `{value, label}` entry's value, else the entry. */
export function choiceValue(entry: unknown): unknown {
  return entry !== null && typeof entry === "object" && "value" in entry
    ? (entry as { value: unknown }).value
    : entry;
}

/** A choice as one line of text: its value, and its label after it in
 *  brackets when it has one. */
export function choiceText(entry: unknown): string {
  const value = String(choiceValue(entry));
  const label = choiceLabel(entry);
  return label && label !== value ? `${value} (${label})` : value;
}

/** A `{value, label}` entry's label, when it has one that is text. */
function choiceLabel(entry: unknown): string | undefined {
  if (entry === null || typeof entry !== "object") return undefined;
  const label = (entry as { label?: unknown }).label;
  return typeof label === "string" ? label : undefined;
}

function isScalar(value: unknown): value is string | number | boolean {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean";
}
