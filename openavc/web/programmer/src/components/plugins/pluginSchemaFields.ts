/**
 * The settings form's copy of the platform's walk of a plugin's
 * CONFIG_SCHEMA (`core/plugin_config.py`, `schema_fields`): each field the
 * schema declares, named by its path through groups, and where its value
 * sits in the saved config.
 *
 * - A field that is not an object, or a group's `fields` that is not, is
 *   passed over. OpenAVC refuses to start such a plugin and its card says
 *   which field; the form still draws the rest.
 * - A group is a heading. The values of the fields inside it are saved
 *   nested under the group's key (`connection.host` is
 *   `config.connection.host`), and a group saved as anything but an object
 *   holds nothing: an edit inside it writes a new one.
 * - A field holds a login by `isSecretSetting`; a group and a `mapping_list`
 *   never do (a list's row has no id to keep a login under).
 *
 * The form draws one level at a time through `schemaLevel` and reads a
 * group's values through `groupValues`. Both sides run
 * `tests/fixtures/plugin_schema_field_cases.json`.
 */
import type { SchemaField } from "../../api/types";
import { isSecretSetting } from "../shared/secretSetting";

/** One field a schema declares. */
export interface SchemaEntry {
  /** Its key, in its group or at the top level. */
  key: string;
  /** Its path through groups: `["connection", "host"]`. */
  path: string[];
  field: SchemaField;
  isGroup: boolean;
  isLogin: boolean;
}

/** The fields one level of a schema declares, in order. A group's own
 *  fields are the next level down, under the group's path. */
export function schemaLevel(schema: unknown, prefix: readonly string[] = []): SchemaEntry[] {
  if (!isObject(schema)) return [];
  return Object.entries(schema).flatMap(([key, field]) =>
    isObject(field) ? [schemaEntry(key, field as unknown as SchemaField, prefix)] : [],
  );
}

function schemaEntry(key: string, field: SchemaField, prefix: readonly string[]): SchemaEntry {
  const isGroup = field.type === "group";
  const isLogin = !isGroup && field.type !== "mapping_list" && isSecretSetting(key, field);
  return { key, path: [...prefix, key], field, isGroup, isLogin };
}

/** Every field a schema declares, a group before the fields inside it. */
export function schemaFields(schema: unknown, prefix: readonly string[] = []): SchemaEntry[] {
  return schemaLevel(schema, prefix).flatMap((entry) =>
    entry.isGroup ? [entry, ...schemaFields(entry.field.fields, entry.path)] : [entry],
  );
}

/** The values the fields inside the group `key` are saved under: the
 *  group's object in `values`, or an empty one when the group is not saved
 *  yet or is saved as anything but an object. */
export function groupValues(values: Record<string, unknown>, key: string): Record<string, unknown> {
  const held = ownValue(values, key);
  return isObject(held) ? held : {};
}

/** The value saved at `path` in `config`, read group by group; undefined
 *  where nothing is saved there. */
export function configValueAt(config: Record<string, unknown>, path: readonly string[]): unknown {
  const last = path[path.length - 1];
  if (last === undefined) return undefined;
  return ownValue(path.slice(0, -1).reduce(groupValues, config), last);
}

/** `config` with `value` at `path`, each group on the way copied (and made,
 *  where it is not saved as an object). */
export function withConfigValueAt(
  config: Record<string, unknown>,
  path: readonly string[],
  value: unknown,
): Record<string, unknown> {
  const [head, ...rest] = path;
  if (head === undefined) return config;
  if (rest.length === 0) return { ...config, [head]: value };
  return { ...config, [head]: withConfigValueAt(groupValues(config, head), rest, value) };
}

function ownValue(values: Record<string, unknown>, key: string): unknown {
  return Object.prototype.hasOwnProperty.call(values, key) ? values[key] : undefined;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
