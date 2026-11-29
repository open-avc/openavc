import type { ActionVisibleWhen, DeviceAction } from "../../api/types";
import {
  SURFACE, blockHolds, evalOperator, readValue, type BlockCondition,
} from "../../api/conditionEval";

/**
 * Whether one `{key, operator, value}` condition holds, by the platform's
 * comparison (`evalOperator`, conditionEval.ts) in the surface mode a screen
 * that shows or hides reads in: text apart from case, a reading that has not
 * arrived unequal to every value, a value that names a key (`$var.wanted`)
 * compared with what that key holds. `$id` in a key, the condition's own or
 * the one its value names, is this device, so a driver can author visibility
 * against its own state without knowing the per-instance id. A condition
 * with no key, or naming an operator nobody knows, never holds, so an action
 * shown only by it stays hidden.
 */
function conditionHolds(
  cond: BlockCondition,
  state: Record<string, unknown>,
  deviceId: string,
): boolean {
  if (typeof cond.key !== "string") return false;
  const read = (key: string) => state[key.split("$id").join(deviceId)];
  try {
    return evalOperator(
      (cond.operator as string | undefined) || "eq", read(cond.key), readValue(cond.value, read), SURFACE,
    );
  } catch {
    return false;
  }
}

/**
 * Evaluate an action's `visible_when`: a condition block, one condition or
 * an `all:` / `any:` group or both, with or without a key of its own beside
 * them, holding when every part present holds (`blockHolds`, the platform's
 * one reading of a block). Missing/empty visible_when is always visible.
 */
export function evalVisibleWhen(
  visibleWhen: ActionVisibleWhen | null | undefined,
  state: Record<string, unknown>,
  deviceId: string,
): boolean {
  if (!visibleWhen) return true;
  return blockHolds(visibleWhen as unknown as BlockCondition, (cond) => conditionHolds(cond, state, deviceId));
}

/**
 * Whether an action should appear given the device's connection state and its
 * `visible_when`. `availability` gates on connectivity ("online" hides while
 * offline, "offline" hides while online, "always" ignores it).
 */
export function isActionVisible(
  action: DeviceAction,
  connected: boolean,
  state: Record<string, unknown>,
  deviceId: string,
): boolean {
  if (action.availability === "online" && !connected) return false;
  if (action.availability === "offline" && connected) return false;
  return evalVisibleWhen(action.visible_when, state, deviceId);
}
