/** What is wrong with a card under Bindings: a device, macro or page it names
 *  that is gone (broken), or something it still needs (incomplete). No React. */

import type { CommandIssues } from "../../../api/commandIssues";
import { actionDanglingRef, actionIncompleteCheck, slotActions, type BindingRefIds } from "../bindingActions";
import { stateKeyDevice } from "../validateProject";

export interface CardStatus {
  kind: "broken" | "incomplete";
  text: string;
  /** The whole reason, when the chip is too small to carry it. */
  detail?: string;
}

const broken = (text: string): CardStatus => ({ kind: "broken", text });
const incomplete = (text: string, detail?: string): CardStatus => ({ kind: "incomplete", text, detail });

/** The status of one interaction's actions. `unrunnable` holds what the
 *  platform says each command still needs. */
export function actionsStatus(
  doMap: Record<string, unknown>,
  interaction: string,
  refIds: BindingRefIds,
  unrunnable: CommandIssues,
): CardStatus | null {
  const actions = slotActions(doMap, interaction);
  const dangling = actions.map((action) => actionDanglingRef(action, refIds)).find(Boolean);
  if (dangling) return broken(dangling);
  if (actions.some(actionIncompleteCheck)) return incomplete("Incomplete");
  const missing = actions.map((action) => unrunnable.get(action)?.join(" ")).find(Boolean);
  return missing ? incomplete("Incomplete", missing) : null;
}

/** The status of a reading. One bound to nothing is worth saying here rather
 *  than only in Validate: it is the moment between "state" being chosen and a
 *  key being picked, and a control left in it goes blank on the canvas with
 *  nothing on screen to explain why. */
export function keyStatus(binding: Record<string, unknown> | null, refIds: BindingRefIds): CardStatus | null {
  if (!binding) return null;
  const key = String(binding.key ?? "");
  const deviceId = stateKeyDevice(key);
  if (deviceId !== null && !refIds.deviceIds.has(deviceId)) return broken(`Device "${deviceId}" not found`);
  const needsNoKey = binding.source === "macro_progress";
  return key.trim() || needsNoKey ? null : incomplete("No state key");
}
