/**
 * Editing a condition block (a control's, a Stream Deck key's or a driver
 * action's `visible_when`, a deck rule's condition) in an editor that shows
 * one group of it: what the editor does not show, the other group and a key
 * the block compares beside its groups, is kept as written on every edit.
 * The block's meaning, every part present holds, is `blockHolds` in
 * api/conditionEval.ts. Used by ConditionGroupEditor and the Driver
 * Builder's actions editor.
 */

/** A block's two groups: `all` (AND) and `any` (OR). */
export type BlockGroup = "all" | "any";

const GROUPS: readonly BlockGroup[] = ["all", "any"];

/** What a block holds that an editor showing one of its groups does not. */
export interface HiddenParts {
  /** The other group, when the block has both. */
  group: BlockGroup | null;
  /** The key the block compares beside its groups, when it names one. */
  key: string | null;
}

/** What `block` holds beside the group `shown` that an editor showing that
 *  group does not show. */
export function hiddenParts(block: object | undefined, shown: BlockGroup): HiddenParts {
  const rec = (block ?? {}) as Record<string, unknown>;
  const other: BlockGroup = shown === "all" ? "any" : "all";
  return { group: other in rec ? other : null, key: ownKey(rec) };
}

/** Whether the editor shows less than the whole block. */
export function hidesPart(hidden: HiddenParts): boolean {
  return hidden.group !== null || hidden.key !== null;
}

/** The key a block compares beside its groups, or null when it names none
 *  (missing or blank): `has_own_condition` in core/condition_eval.py. */
function ownKey(rec: Record<string, unknown>): string | null {
  return rec.key === undefined || rec.key === null || rec.key === "" ? null : String(rec.key);
}

/**
 * The block with the conditions of the group the editor shows (`shown`)
 * replaced, written under `writeAs` (the same group, or the other when the
 * editor switches AND and OR, which it offers only when the block has no
 * other group), and everything else in it kept: the other group, a key
 * beside them, extras the runtime tolerates. A group left with no condition
 * is dropped, since a save refuses an empty one: what remains is the other
 * group, or the key beside it as the one condition, and with neither the
 * block is gone (undefined).
 */
export function withGroupConditions<T extends object>(
  block: T | undefined,
  shown: BlockGroup,
  conditions: readonly unknown[],
  writeAs: BlockGroup = shown,
): T | undefined {
  const rest = extraKeys((block ?? {}) as Record<string, unknown>, [shown, writeAs]);
  if (conditions.length > 0) return { ...rest, [writeAs]: conditions } as T;
  const keepsAPart = GROUPS.some((group) => group in rest) || ownKey(rest) !== null;
  return keepsAPart ? (rest as T) : undefined;
}

/**
 * What an editor showing one group writes for `conditions` under `writeAs`,
 * or undefined when nothing is left. With a part it does not show
 * (`shown.hidden`), the block stays a group and keeps that part
 * (`withGroupConditions`); else one condition is written bare and several
 * as one group. Used by ConditionGroupEditor.
 */
export function editedBlock<T extends object>(
  block: T | undefined,
  shown: { mode: BlockGroup; hidden: HiddenParts },
  conditions: readonly object[],
  writeAs: BlockGroup = shown.mode,
): T | undefined {
  if (hidesPart(shown.hidden)) return withGroupConditions(block, shown.mode, conditions, writeAs);
  if (conditions.length < 2) return conditions[0] as T | undefined;
  return { [writeAs]: conditions } as T;
}

/**
 * Keys of `obj` outside the recognized set: carried across visible_when
 * restructures so hand-authored extras survive a round-trip through the
 * editor (the runtime tolerates unknown keys, so the editor must too).
 */
export function extraKeys(
  obj: Record<string, unknown>,
  known: readonly string[],
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(obj)) {
    if (!known.includes(k)) out[k] = v;
  }
  return out;
}
