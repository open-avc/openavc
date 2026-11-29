// Pure logic for the Simulation tab editor, split out so it can be unit
// tested without React (see openavc/tests/test_simulator_editor_helpers.py).
// The editor component imports these; keep this file free of React/DOM
// imports. Mirrors configSchemaHelpers.ts / responseBuilderHelpers.ts.

import { readTruth } from "../../api/conditionEval";
import { SIMULATOR_OVERFLOW_ACTIONS, SINGLE_CLIENT_MODES } from "../../api/types";
import { valueTypeTraits } from "../shared/valueTypeTraits";

export interface SimErrorMode {
  behavior?: string;
  description?: string;
  set_state?: Record<string, unknown>;
}

/** Each error mode as the simulator reads it: a mode is a mapping, and one
 *  written as anything else holds none of its settings. */
export function errorModesOf(
  modes: Readonly<Record<string, unknown>> | undefined,
): Record<string, SimErrorMode> {
  return Object.fromEntries(
    Object.entries(modes ?? {}).map(([key, mode]) => [key, isMapping(mode) ? mode : {}]),
  );
}

function isMapping(value: unknown): value is SimErrorMode {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The wire-level behaviors the simulator transports actually read
 *  (has_error_behavior in the TCP/UDP/HTTP/OSC/MQTT servers). "" is the
 *  state-change-only form: the mode carries no behavior key and only
 *  applies its set_state values when injected. */
export const SIM_ERROR_BEHAVIORS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "", label: "State Change Only" },
  { value: "no_response", label: "No Response" },
  { value: "corrupt_response", label: "Corrupt Response" },
];

/**
 * Parse the Response Delay input into the stored delays map. 0 is a valid
 * authored value (an instantaneous response) — the old `|| 0.05` fallback
 * silently snapped it back. Empty/unparseable/negative input means "unset":
 * the key is removed and the simulator waits its own default
 * (DEFAULT_REPLY_DELAY, the one every simulated device uses).
 * Returns undefined when no delays remain so the YAML stays clean.
 */
export function setCommandResponseDelay(
  delays: Record<string, unknown> | undefined,
  raw: string,
): Record<string, unknown> | undefined {
  const next = { ...delays };
  const n = parseFloat(raw);
  if (Number.isFinite(n) && n >= 0) {
    next.command_response = n;
  } else {
    delete next.command_response;
  }
  return Object.keys(next).length > 0 ? next : undefined;
}

/** What a simulated device does when its buffer is full (the contract's
 *  SIMULATOR_OVERFLOW_ACTIONS). */
export type SimOverflowAction = (typeof SIMULATOR_OVERFLOW_ACTIONS)[number];

/** A driver's simulator.capacity declaration. */
export interface SimCapacity {
  rx_buffer: number;
  process_ms: number;
  on_overflow?: SimOverflowAction;
}

/** What a new capacity declaration starts from: the simulator's own numbers,
 *  for the author to replace with the device's. */
export const SIM_CAPACITY_START: SimCapacity = { rx_buffer: 128, process_ms: 20 };

/**
 * Change one capacity number from a text field. A blank or unreadable entry
 * keeps the old value: both numbers are required while capacity is declared.
 */
export function setCapacityNumber(
  capacity: SimCapacity,
  key: "rx_buffer" | "process_ms",
  raw: string,
): SimCapacity {
  const n = key === "rx_buffer" ? parseInt(raw, 10) : parseFloat(raw);
  const floor = key === "rx_buffer" ? 1 : 0;
  if (!Number.isFinite(n) || n < floor) return capacity;
  return { ...capacity, [key]: n };
}

/** What a device that serves one TCP control connection at a time does when
 *  another arrives (simulator.single_client: the contract's
 *  SINGLE_CLIENT_MODES). */
export type SimSingleClient = (typeof SINGLE_CLIENT_MODES)[number];

/** The Connections choice as it is written: "" (answer every connection) is
 *  written by leaving the key out. */
export function simSingleClient(value: string): SimSingleClient | undefined {
  return SINGLE_CLIENT_MODES.find((mode) => mode === value);
}

/** Set what the device does when full. The table's first action (discard)
 *  is the default, so it, or a word the table does not hold, is written by
 *  leaving the key out. */
export function setCapacityOverflow(capacity: SimCapacity, value: string): SimCapacity {
  const next = { ...capacity };
  const action = SIMULATOR_OVERFLOW_ACTIONS.find((a) => a === value);
  if (action && action !== SIMULATOR_OVERFLOW_ACTIONS[0]) next.on_overflow = action;
  else delete next.on_overflow;
  return next;
}

/**
 * Set or clear an error mode's behavior. "" (State Change Only) removes the
 * key entirely — the runtime treats a behavior-less mode as set_state-only,
 * and writing behavior: "" would export a meaningless field.
 */
export function applyErrorModeBehavior(
  mode: SimErrorMode,
  behavior: string,
): SimErrorMode {
  const next = { ...mode };
  if (behavior === "") delete next.behavior;
  else next.behavior = behavior;
  return next;
}

/** A value typed for a state variable (its Initial State, an error mode's
 *  set_state) read as the variable's declared type: a real number, a whole
 *  one, true or false (a word or number that means true is true, anything
 *  else false: `readTruth`), else the text as typed. */
export function coerceSimStateValue(varType: string | undefined, raw: string): unknown {
  if (varType === "boolean") return readTruth(raw) === true;
  const traits = valueTypeTraits(varType);
  if (traits?.numeric) return (traits.real ? parseFloat(raw) : parseInt(raw)) || 0;
  return raw;
}

/** Add a set_state entry for the first state variable the mode doesn't
 *  already change. Returns the mode unchanged when every variable is used
 *  (or none exist). */
export function addErrorModeStateEntry(
  mode: SimErrorMode,
  stateVarNames: string[],
): SimErrorMode {
  const used = mode.set_state ?? {};
  const unused = stateVarNames.find((v) => !(v in used));
  if (unused === undefined) return mode;
  return { ...mode, set_state: { ...used, [unused]: "" } };
}

/** Point a set_state entry at a different state variable, keeping its value
 *  and entry order. The editor's dropdown excludes variables the mode
 *  already changes, so a rename can't merge two entries. */
export function renameErrorModeStateVar(
  mode: SimErrorMode,
  oldVar: string,
  newVar: string,
): SimErrorMode {
  const next: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(mode.set_state ?? {})) {
    next[k === oldVar ? newVar : k] = v;
  }
  return { ...mode, set_state: next };
}

/** Remove a set_state entry; drops the set_state key when the last entry
 *  goes so the YAML stays clean. */
export function removeErrorModeStateEntry(
  mode: SimErrorMode,
  varName: string,
): SimErrorMode {
  const next = { ...(mode.set_state ?? {}) };
  delete next[varName];
  const out = { ...mode };
  if (Object.keys(next).length > 0) out.set_state = next;
  else delete out.set_state;
  return out;
}
