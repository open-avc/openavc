/**
 * Which of a device's live keys its page lists in Live State, and how each
 * value reads there.
 *
 * A driver that manages child entities declares their types, and a key under
 * one (`device.<id>.<type>.<paddedId>.<prop>`) belongs to the Child Entities
 * panel, not this flat list: a fully loaded controller has tens of thousands
 * of them. They are hidden here only (the state store, scripts, macros,
 * triggers and the cloud relay still see every key), and counted, because the
 * count is what the Live State table says lives in the panel above it. Which
 * children they belong to (`childRoster`) is how that panel hears its roster
 * changed: a child that takes another's place leaves the count where it was.
 * Both ignore the filter.
 *
 * A reading the driver declares that has never reported says so
 * (`unreported`), and one live state has no key for at all (a device that is
 * not running yet) is listed too, after the rest, so it can be monitored from
 * here before its first value.
 *
 * A value reads rounded to the precision the driver declares for it
 * (`readingText`), with the full value kept for a tooltip when rounding
 * shortened it. The filter matches a key or the value as shown.
 */
import type { DeclaredReading } from "../../components/shared/MonitorControl";
import { readingText, valueText } from "../../components/shared/booleanWords";

/** What a driver declares about a device-level reading: its label, unit and
 *  type (which Monitor fills in from), and its precision. */
export type StateVariables = Record<string, DeclaredReading & { step?: unknown }>;

export interface LiveStateRow {
  /** The key below `device.<id>.`. */
  key: string;
  /** The value as live state holds it. */
  value: unknown;
  /** The value as the table shows it. */
  shown: string;
  /** The full value, when rounding shortened it. */
  full?: string;
  /** A reading the driver declares that has not reported a value yet. */
  unreported?: boolean;
}

/** The readings a device's driver declares: the running driver's, else, for
 *  a device nothing runs (disabled, say), whose answer declares nothing, the
 *  installed driver's, as the State tab reads them. */
export function declaredStateVariables(
  running: Record<string, unknown> | undefined,
  installed: { state_variables?: Record<string, unknown> } | undefined,
): StateVariables {
  const driver = running && Object.keys(running).length > 0 ? running : installed;
  return (driver?.state_variables ?? {}) as StateVariables;
}

/** The child types a driver declares (`child_entity_types`). */
export function childTypeNames(driverInfo: Record<string, unknown> | undefined): Set<string> {
  const cet = driverInfo?.child_entity_types as Record<string, unknown> | undefined;
  return cet ? new Set(Object.keys(cet)) : new Set<string>();
}

/** What decides a device's rows besides live state itself. */
export interface RowRules {
  /** The child types its driver declares (`childTypeNames`). */
  childTypes: Set<string>;
  declared: StateVariables;
  /** The filter box's words, trimmed and lower-cased. */
  filter: string;
}

/** What a device's page draws from its live keys. */
export interface DeviceStateRows {
  rows: LiveStateRow[];
  /** How many child keys were left to the Child Entities panel. */
  childKeyCount: number;
  /** Which children those keys belong to, as one value that changes when a
   *  child comes or goes (`zone.03|zone.07`). */
  childRoster: string;
}

/** The rows Live State lists for a device, in the order live state holds
 *  them, then the declared readings it has no value for, and what it left to
 *  the Child Entities panel. */
export function deviceStateRows(
  liveState: Record<string, unknown>,
  deviceId: string,
  { childTypes, declared, filter }: RowRules,
): DeviceStateRows {
  const prefix = `device.${deviceId}.`;
  const own = Object.entries(liveState)
    .filter(([fullKey]) => fullKey.startsWith(prefix))
    .map(([fullKey, value]) => [fullKey.slice(prefix.length), value] as const);
  const heard = own.filter(([key]) => !isChildKey(key, childTypes));
  const childKeys = own.map(([key]) => key).filter((key) => isChildKey(key, childTypes));
  const unheard = Object.keys(declared).filter((key) => !(`${prefix}${key}` in liveState));
  const rows = [
    ...heard.map(([key, value]) => liveRow(key, value, declared)),
    ...unheard.map(unheardRow),
  ];
  return {
    rows: rows.filter((row) => matchesFilter(row, filter)),
    childKeyCount: childKeys.length,
    childRoster: rosterOf(childKeys),
  };
}

/** The children `childKeys` belong to (`<type>.<id>`), each once, in order. */
function rosterOf(childKeys: string[]): string {
  const children = new Set<string>();
  // A child's keys mostly follow one another, so most start as the last one's
  // did. None starts with a dot, so the first key is always read.
  let lastChild = ".";
  for (const key of childKeys) {
    if (key.startsWith(lastChild)) continue;
    const child = key.split(".", 2).join(".");
    children.add(child);
    lastChild = `${child}.`;
  }
  return [...children].sort().join("|");
}

/** One key's row, the value as the table shows it. */
function liveRow(key: string, value: unknown, declared: StateVariables): LiveStateRow {
  const shown = readingText(value, declared[key]);
  const full = valueText(value);
  return { key, value, shown, full: full !== shown ? full : undefined, unreported: isUnset(value) && key in declared };
}

/** The row of a declared reading live state has no key for. */
function unheardRow(key: string): LiveStateRow {
  return { key, value: undefined, shown: "", unreported: true };
}

function isUnset(value: unknown): boolean {
  return value === null || value === undefined;
}

function isChildKey(key: string, childTypes: Set<string>): boolean {
  if (childTypes.size === 0) return false;
  const dot = key.indexOf(".");
  return dot > 0 && childTypes.has(key.slice(0, dot));
}

function matchesFilter(row: LiveStateRow, filter: string): boolean {
  if (!filter) return true;
  return row.key.toLowerCase().includes(filter) || row.shown.toLowerCase().includes(filter);
}

/** The keys that hold a list a command's or an action's parameter picker
 *  reads (`options_state`): a JSON-encoded {value, label} list, which Live
 *  State summarises by label instead of showing the raw JSON. */
export function optionFeedKeys(
  commands: Record<string, unknown> | undefined,
  driverInfo: Record<string, unknown> | undefined,
): Set<string> {
  const keys = new Set<string>();
  for (const cmd of Object.values(commands ?? {})) addFeedKeys(keys, cmd);
  const actions = driverInfo?.actions;
  if (Array.isArray(actions)) {
    for (const a of actions) addFeedKeys(keys, a);
  }
  return keys;
}

/** The `options_state` keys a command's or an action's parameters read. */
function addFeedKeys(keys: Set<string>, entry: unknown): void {
  const params = (entry as { params?: unknown } | null)?.params;
  if (!params || typeof params !== "object") return;
  for (const def of Object.values(params as Record<string, unknown>)) {
    const os = (def as { options_state?: unknown } | null)?.options_state;
    if (typeof os === "string" && os) keys.add(os);
  }
}
