/**
 * THE monitor rule, in the IDE: whether a monitored reading is all right.
 *
 * THIS MIRRORS `openavc/core/monitors.py` AND MUST NOT DRIFT FROM IT. The
 * server compiles the same declaration into the alert that reaches somebody's
 * phone; this file decides what the Dashboard tile beside them says. A tile
 * reading calm while an alert is firing over it is worse than either alone, so
 * `tests/test_monitor_parity.py` and `monitorHelpers.test.ts` push the shared
 * corpus in `tests/fixtures/monitor_parity_cases.json` through both sides and
 * compare answer for answer. Change a rule here and it lands there in the same
 * commit, or the suite goes red.
 *
 * Two rules the corpus exists to hold:
 *   - A monitor with no limits declared is UNSET, never NORMAL. Green is a
 *     claim, and nobody made it.
 *   - A boolean never renders as `true` / `false`.
 */

import { PROJECT_VALUES } from "./projectValues.gen";
import type { MonitorConfig, MonitorStateEntry } from "./types";
import { NO, YES } from "../components/shared/booleanWords";
import { matchKey } from "./conditionEval";
import { asNumber } from "./valueWords";

export const UNSET = "unset";
export const NO_VALUE = "no_value";
export const NORMAL = "normal";
export const ABNORMAL = "abnormal";

export type MonitorStatus =
  | typeof UNSET
  | typeof NO_VALUE
  | typeof NORMAL
  | typeof ABNORMAL;

/** What a bare boolean reads as when the author wrote no words for it. */
const BOOLEAN_WORDS: Record<string, string> = { true: YES, false: NO };

/** A state's key as a summary of the normal set names it (`normal_values`):
 *  a key spelling a boolean lowercased, so the words for true and false find
 *  it. Only a name: which state a reading is, is `matchKey`'s (`pickedState`). */
function norm(value: unknown): string {
  if (typeof value === "boolean") return value ? "true" : "false";
  const text = String(value);
  const lowered = text.toLowerCase();
  return lowered === "true" || lowered === "false" ? lowered : text;
}

/** The values this monitor calls normal, normalised, in declared order.
 *  A states entry carrying only a label is vocabulary, not a limit. */
export function normalValues(monitor: MonitorConfig): string[] {
  const states = monitor.states;
  if (!states || typeof states !== "object") return [];
  const out: string[] = [];
  for (const [value, entry] of Object.entries(states)) {
    if (entry && (entry as MonitorStateEntry).normal === true) out.push(norm(value));
  }
  return out;
}

/** The declared range, as the two numbers this rule can actually compare.
 *
 *  A bound that is not a number is not a limit — `normal_max: "warm"` states
 *  nothing that can be evaluated, so nothing is claimed and the reading stays
 *  informational. Same answer `monitorStatus` already gives when the *reading*
 *  is not a number under a declared range.
 *
 *  The types say this cannot happen and the types are not the authority: the
 *  same declaration is read on the cloud straight off the wire as raw JSON.
 *  Before this, the two sides answered a word-valued bound three different
 *  ways — Python raised, and here `num < "warm"` is `false`, so a reading
 *  outside a limit nobody could evaluate quietly drew as NORMAL. */
export function normalBounds(monitor: MonitorConfig): [number | null, number | null] {
  return [asNumber(monitor.normal_min), asNumber(monitor.normal_max)];
}

/** Whether anybody said what normal looks like for this reading. "Said
 *  something" is not enough — it has to be something this rule can evaluate. */
export function hasLimits(monitor: MonitorConfig): boolean {
  const [low, high] = normalBounds(monitor);
  if (low !== null || high !== null) return true;
  return normalValues(monitor).length > 0;
}

/** The state of `monitor.states` a reading picks, read as every authored map
 *  is read (`match_key`: the exact key, then one apart from case, then one
 *  the reading equals as a boolean or number), or null. `value_among` and
 *  `monitor_word` in monitors.py pick the same one, so a device whose "Mic"
 *  and "mic" are different inputs reads "mic" as its own state. */
function pickedState(monitor: MonitorConfig, value: unknown): MonitorStateEntry | null {
  const states = monitor.states;
  if (!states || typeof states !== "object") return null;
  const picked = matchKey(Object.keys(states), value);
  const entry = picked === null ? null : states[picked];
  return entry && typeof entry === "object" ? (entry as MonitorStateEntry) : null;
}

/** Is this reading all right. `value` is undefined/null for a key that has
 *  never reported — which is NO_VALUE even under limits, because "it has not
 *  told us" is a different sentence from "it is wrong". */
export function monitorStatus(monitor: MonitorConfig, value: unknown): MonitorStatus {
  if (!hasLimits(monitor)) return UNSET;
  if (value === undefined || value === null) return NO_VALUE;

  if (normalValues(monitor).length > 0) {
    return pickedState(monitor, value)?.normal === true ? NORMAL : ABNORMAL;
  }

  const [low, high] = normalBounds(monitor);
  const num = asNumber(value);
  // A range was declared and the reading is not a number. Saying ABNORMAL
  // would be a judgement about a value the limits cannot address.
  if (num === null) return UNSET;
  if (low !== null && num < low) return ABNORMAL;
  if (high !== null && num > high) return ABNORMAL;
  return NORMAL;
}

/** The word for this value, or null when the value speaks for itself: the
 *  author's word for the state the reading picks, then Yes/No for a bare
 *  boolean. */
export function monitorWord(monitor: MonitorConfig, value: unknown): string | null {
  if (value === undefined || value === null) return null;
  const label = pickedState(monitor, value)?.label;
  if (label) return String(label);
  if (typeof value === "boolean") return BOOLEAN_WORDS[norm(value)];
  return null;
}

/** What to call this reading. Falls back to the key so a tile is never blank. */
export function monitorLabel(monitor: MonitorConfig): string {
  const label = monitor.label;
  if (typeof label === "string" && label.trim()) return label;
  return monitor.key ?? "";
}

/** The clamp on a declared decimal place count: the project schema's bound on
 *  a monitor's `display_decimals`, from its generated table
 *  (core/project_loader.py). `toFixed` throws a RangeError outside 0..100,
 *  and a stray value must not take a tile down mid-render. */
const DECIMALS = PROJECT_VALUES.MonitorConfig.display_decimals;

/** Above this `toFixed` returns exponential notation; past it both sides print
 *  the number as it reads, so they cannot disagree. */
const TOFIXED_EXPONENTIAL_AT = 1e21;

/** How many decimals this reading is shown to, or null for as-reported.
 *  Unset is not zero — a reading nobody rounded prints as it arrived. */
export function displayDecimals(monitor: MonitorConfig): number | null {
  const raw = monitor.display_decimals;
  if (raw === undefined || raw === null || typeof raw === "boolean") return null;
  const n = Number(raw);
  if (!Number.isFinite(n)) return null;
  return Math.max(DECIMALS.min, Math.min(DECIMALS.max, Math.trunc(n)));
}

/** Value plus unit, as a tile shows it. "—" when nothing has reported —
 *  no value is not zero.
 *
 *  A number is rounded to the declared decimals; the author's word for a value
 *  and any text the device reports are shown exactly as they are, the same
 *  rule the panel's Label follows. `toFixed` is the spelling BOTH sides use —
 *  monitors.py reimplements it with Decimal rather than Python's own format,
 *  which rounds halves the other way (see `_to_fixed` there). */
export function monitorReading(monitor: MonitorConfig, value: unknown): string {
  if (value === undefined || value === null) return "—";
  const word = monitorWord(monitor, value);
  if (word) return word;
  let shown = String(value);
  const decimals = displayDecimals(monitor);
  if (decimals !== null) {
    const num = asNumber(value);
    // Past the threshold it is `String(num)`, not `String(value)`: a numeric
    // STRING that big would otherwise keep its own spelling here and take the
    // float's on the server, which is the divergence this guard exists to close.
    if (num !== null) {
      shown = Math.abs(num) >= TOFIXED_EXPONENTIAL_AT
        ? String(num)
        : num.toFixed(decimals);
    }
  }
  const unit = monitor.unit?.trim();
  return unit ? `${shown} ${unit}` : shown;
}

// --- Keeping the list honest (mirrors monitors.py) ---

/** Monitors left after a device goes, its child entities included. */
export function dropMonitorsForDevice(
  monitors: MonitorConfig[],
  deviceId: string,
): MonitorConfig[] {
  const prefix = `device.${deviceId}.`;
  return monitors.filter((m) => !m.key.startsWith(prefix));
}

/** Monitors left after a variable goes. */
export function dropMonitorsForVariable(
  monitors: MonitorConfig[],
  variableId: string,
): MonitorConfig[] {
  const key = `var.${variableId}`;
  return monitors.filter((m) => m.key !== key);
}

/** Follow a renamed key, so a rename does not quietly orphan what it watched. */
export function renameMonitorKey(
  monitors: MonitorConfig[],
  oldKey: string,
  newKey: string,
): MonitorConfig[] {
  return monitors.map((m) => (m.key === oldKey ? { ...m, key: newKey } : m));
}
