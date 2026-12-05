/**
 * Whether a plugin settings field is shown beside the values next to it: its
 * siblings, or a list row's other columns.
 *
 * A field shows unless its `visible_when`, an object, names a value one of
 * them does not hold exactly (`===`: true is not 1, a missing value matches
 * nothing, null matches only a saved null). A `visible_when` that is not an
 * object is no rule. A hidden field keeps its value, and the platform reads
 * what a plugin's settings name in the project (`core/plugin_config.py`
 * `field_shown`) by the same rule, so a delete never lists a setting this
 * form does not show. Both run `tests/fixtures/plugin_field_shown_cases.json`.
 */
export function fieldShown(field: unknown, values: Record<string, unknown>): boolean {
  const rule = isObject(field) ? field.visible_when : undefined;
  if (!isObject(rule)) return true;
  return Object.entries(rule).every(([key, wanted]) => Object.prototype.hasOwnProperty.call(values, key) && values[key] === wanted);
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
