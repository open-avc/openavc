/**
 * The runtime's comparison of a reading with what an author wrote, for a
 * screen that judges a condition without the server: the trigger editor's
 * "Evaluated now", the page reviews and a driver action's visibility on the
 * device page (views/devices/actionVisibility.ts). A block of conditions
 * (`all`, `any`, both, a key beside them) is read by `blockHolds`: every part
 * present holds, over the corpus's `blocks`; `blockParts` is its shape read
 * once, which the UI Builder's stacking check (reviewStacking.ts) reads too.
 *
 * Mirrors openavc/core/condition_eval.py, THE rule, which macros, triggers
 * and the server's panel press ask; the panel's own copy is
 * web/panel/modules/compare.js. All three run the corpus in
 * tests/fixtures/condition_parity_cases.json in both modes
 * (tests/test_condition_parity.py, conditionEval.test.ts and
 * tests/test_panel_condition_parity.py), so a preview cannot say FALSE about a
 * trigger the runtime fires: text compares without regard to case, a boolean
 * compares with the words and numbers that mean it, a number written as text
 * equals the number, and a value that has not been reported never matches.
 *
 * A condition's value may name a key (`$var.wanted`): `readValue` reads
 * what that key holds, over tests/fixtures/condition_reference_cases.json,
 * which the other two copies run too.
 *
 * The operators, their other spellings and the places a condition sits are
 * not copied: they come from conditionOperators.gen.ts, rendered from
 * condition_eval.py, and the editors' pickers read them through
 * `writtenOperator` and `knownOperator` here.
 *
 * State holds strings, numbers, booleans and null, and that is what is
 * mirrored. Two limits: text is lower-cased where Python case-folds (they differ
 * only outside ASCII, "ß" for one), and Python's int and float are one number
 * here, which changes no answer.
 */

import { asNumber } from "./monitorHelpers";
import { FALSE_WORDS, TRUE_WORDS } from "./types.gen";
import {
  ANY_CHANGE, OPERATORS, OPERATOR_ALIASES, PLACES, VALUELESS_OPERATORS,
  type ConditionPlace, type Operator,
} from "./conditionOperators.gen";

/** A reader that acts (a macro, a trigger) makes no decision on a reading
 *  that has not arrived: never equal, never not-equal. The default. */
export const DECIDE = "decide";
/** A reader that shows or hides (the panel, a page review) reads one as
 *  unequal to every value, so `power != on` holds before the device reports. */
export const SURFACE = "surface";
export type ConditionMode = typeof DECIDE | typeof SURFACE;
/** Whether a reading that has not arrived holds `ne`, by mode: `MODES` in
 *  condition_eval.py. */
export const MODES: Record<ConditionMode, boolean> = { [DECIDE]: false, [SURFACE]: true };

/** An operator's own name: itself, or the one its other spelling names (the
 *  runtime's list, conditionOperators.gen.ts). Null for anything else, a name
 *  in another case and one that is not text included: `canonical_operator`. */
export function knownOperator(op: unknown): Operator | null {
  if (typeof op !== "string") return null;
  if (Object.prototype.hasOwnProperty.call(OPERATOR_ALIASES, op)) return OPERATOR_ALIASES[op as keyof typeof OPERATOR_ALIASES];
  return (OPERATORS as readonly string[]).includes(op) ? (op as Operator) : null;
}

/** The operator a condition names where it sits, as written: at a place that
 *  takes a State Change trigger's own `any`, one left out, blank or null reads
 *  as it; elsewhere one left out reads as `eq`. An alias stays itself and a
 *  word nobody knows stays that word: `written_operator`, over
 *  tests/fixtures/written_operator_cases.json. With no place given, a
 *  condition that does not take `any` (a control's visibility, say). */
export function writtenOperator(op: unknown, where?: ConditionPlace): unknown {
  if (where !== undefined && PLACES[where].takes_any_change) return op || ANY_CHANGE;
  return op === undefined ? "eq" : op;
}

/** Whether the place takes `op` (written as `writtenOperator` reads it): an
 *  operator or another spelling of one, or `any` where it is a place's own. */
export function takesOperator(op: unknown, where?: ConditionPlace): boolean {
  if (knownOperator(op) !== null) return true;
  return op === ANY_CHANGE && where !== undefined && PLACES[where].takes_any_change;
}

/** Whether `op` asks for no value to compare with where it sits: an operator
 *  that reads none, or a place's own `any`. */
export function readsNoValue(op: unknown, where?: ConditionPlace): boolean {
  const canonical = knownOperator(op);
  if (canonical !== null) return (VALUELESS_OPERATORS as readonly string[]).includes(canonical);
  return takesOperator(op, where);
}

/** The groups a block reads, by name, in the order a sentence names them. */
export type ConditionGroup = "all" | "any";

/** The groups a condition carries (each of `all` and `any` that a block
 *  reads: a list holding a condition), which a macro step's or a trigger's
 *  condition cannot check, so it fails its step or never fires:
 *  `condition_groups`, over tests/fixtures/condition_groups_cases.json. */
export function conditionGroups(condition: object): ConditionGroup[] {
  const written = condition as BlockCondition;
  return (["all", "any"] as const).filter((name) => groupConditions(written[name]).length > 0);
}

/** A value as a number to compare: `asNumber`'s reading, and a boolean as 1
 *  or 0 so `true < 2` orders as it always has. */
function coerceNumeric(value: unknown): number | null {
  if (typeof value === "boolean") return value ? 1 : 0;
  return asNumber(value);
}

/** A value read as true or false, or null when it is neither: the rule of
 *  openavc/drivers/truth_words.py, whose words types.gen.ts carries. A
 *  boolean is itself; a word trimmed and apart from case (on, true, yes,
 *  enabled; off, false, no, disabled); a number by value, non-zero true. */
export function readTruth(value: unknown): boolean | null {
  if (typeof value === "boolean") return value;
  if (typeof value === "string") {
    const word = value.trim().toLowerCase();
    if (TRUE_WORDS.has(word)) return true;
    if (FALSE_WORDS.has(word)) return false;
  }
  const number = asNumber(value);
  return number === null || !Number.isFinite(number) ? null : number !== 0;
}

/** Python's bool(): only None, False, 0 and "" are false (NaN is true). */
function pythonTruthy(value: unknown): boolean {
  if (value === null || value === undefined || value === false || value === "") return false;
  if (typeof value === "number") return value !== 0;
  return true;
}

type Order = <T extends number | string>(a: T, t: T) => boolean;
const ORDERINGS: Record<Exclude<Operator, "eq" | "ne" | "truthy" | "falsy">, Order> = {
  gt: (a, t) => a > t,
  lt: (a, t) => a < t,
  gte: (a, t) => a >= t,
  lte: (a, t) => a <= t,
};

/** `eq` or `ne`: never equal, and not-equal only in the surface mode, while
 *  the reading has not arrived; never either against an authored null. */
function equality(op: string, actual: unknown, target: unknown, mode: ConditionMode): boolean {
  if (target == null) return false;
  if (actual == null) return op === "ne" && MODES[mode];
  return same(actual, target) === (op === "eq");
}

/** An ordering: as numbers when both read as one, else two words as text. */
function ordering(order: Order, actual: unknown, target: unknown): boolean {
  if (actual == null || target == null) return false;
  const a = coerceNumeric(actual);
  const t = coerceNumeric(target);
  if (a !== null && t !== null) return order(a, t);
  return typeof actual === "string" && typeof target === "string" && order(actual, target);
}

/** Equal as booleans when one side is a boolean and both read as one; else null. */
function booleansEqual(actual: unknown, target: unknown): boolean | null {
  if (typeof actual !== "boolean" && typeof target !== "boolean") return null;
  const a = readTruth(actual);
  const t = readTruth(target);
  return a === null || t === null ? null : a === t;
}

/** Equal as numbers when the types differ and both read as one; else null. */
function numbersEqual(actual: unknown, target: unknown): boolean | null {
  if (typeof actual === typeof target) return null;
  const a = coerceNumeric(actual);
  const t = coerceNumeric(target);
  return a === null || t === null ? null : a === t;
}

/** Whether two values, neither of them missing, are equal under the rule:
 *  as booleans, else as numbers, else as words apart from case. */
function same(actual: unknown, target: unknown): boolean {
  const answer = booleansEqual(actual, target) ?? numbersEqual(actual, target);
  if (answer !== null) return answer;
  return typeof actual === "string" && typeof target === "string"
    ? actual.toLowerCase() === target.toLowerCase()
    : actual === target;
}

/** `eval_operator(op, actual, target, mode)`. Throws on an operator the
 *  runtime does not know, as the runtime does; a trigger treats that as not
 *  passing. One that is not text names none, though a one-item list would
 *  look up as its item. */
export function evalOperator(
  op: string, actual: unknown, target: unknown, mode: ConditionMode = DECIDE,
): boolean {
  const canonical = knownOperator(op);
  if (canonical === null) {
    throw new Error(`Unknown condition operator: '${op}'. Valid operators: ${OPERATORS.join(", ")}`);
  }
  if (target === NOT_ARRIVED) return againstNotArrived(canonical, actual, mode);
  return byOperator(canonical, actual, target, mode);
}

/** `actual canonical target`, for an operator the runtime knows. */
function byOperator(canonical: Operator, actual: unknown, target: unknown, mode: ConditionMode): boolean {
  if (canonical === "eq" || canonical === "ne") return equality(canonical, actual, target, mode);
  if (canonical === "truthy") return pythonTruthy(actual);
  if (canonical === "falsy") return !pythonTruthy(actual);
  return ordering(ORDERINGS[canonical], actual, target);
}

/** Whether a reading equals an authored value: `eq`, the same in both modes. */
export function sameValue(actual: unknown, target: unknown): boolean {
  return evalOperator("eq", actual, target);
}

/** The key a condition's value names (`$var.wanted` names `var.wanted`), or
 *  null for a value compared as written: anything but text that starts with
 *  `$`. A `$` alone names the empty key, which never has a value.
 *  `referenced_key` in core/value_resolver.py. */
export function referencedKey(value: unknown): string | null {
  return typeof value === "string" && value.startsWith("$") ? value.slice(1) : null;
}

/** The keys a condition reads: its own, and the one its value names
 *  (`condition_keys` in condition_eval.py). */
export function conditionKeys(condition: { key?: unknown; value?: unknown }): string[] {
  const keys = typeof condition.key === "string" && condition.key ? [condition.key] : [];
  const named = referencedKey(condition.value);
  if (named && !keys.includes(named)) keys.push(named);
  return keys;
}

/** One condition of a block, as `blockHolds` hands it to its judge. */
export type BlockCondition = Record<string, unknown>;

type Judge = (condition: BlockCondition) => boolean;

/** The conditions in one group: the objects in it, when it is a list. */
function groupConditions(group: unknown): BlockCondition[] {
  if (!Array.isArray(group)) return [];
  return group.filter((item): item is BlockCondition => item !== null && typeof item === "object" && !Array.isArray(item));
}

/** Whether a block with a group names a key of its own beside it. */
function hasOwnCondition(block: BlockCondition): boolean {
  return block.key !== undefined && block.key !== null && block.key !== "";
}

/** A condition block read into what its meaning asks of it: `every`
 *  condition must hold, and one of `some` when it has any. */
export interface BlockParts {
  every: BlockCondition[];
  some: BlockCondition[];
}

/** A condition block as the two lists its meaning reads, which `blockHolds`
 *  and `blockConditions` ask, and the UI Builder's proof that two stacked
 *  controls are never shown together (ui-builder/reviewStacking.ts). A block
 *  with no group is one condition, the block itself, in `every`; else
 *  `every` holds its own key's condition when it names one, then each in
 *  `all`, and `some` each in `any`. A group counts when it is a list holding
 *  a condition, anything else in it passed over; a group with none asks
 *  nothing. `block_parts` in condition_eval.py. */
export function blockParts(block: BlockCondition): BlockParts {
  const every = groupConditions(block.all);
  const some = groupConditions(block.any);
  if (every.length === 0 && some.length === 0) return { every: [block], some: [] };
  return { every: [...(hasOwnCondition(block) ? [block] : []), ...every], some };
}

/** Whether a condition block (a control's or a driver action's
 *  `visible_when`, a reply rule's `only_when`) holds, `holds` judging each
 *  `{key, operator, value}` in it: every part present holds, the block's own
 *  key's comparison, each condition in `all` and at least one in `any`
 *  (`blockParts`); a block with no group is one condition `holds` decides.
 *  `block_holds` in condition_eval.py, over the corpus's `blocks`. */
export function blockHolds(block: BlockCondition, holds: Judge): boolean {
  const { every, some } = blockParts(block);
  return every.every((c) => holds(c)) && (some.length === 0 || some.some((c) => holds(c)));
}

/** Every condition `blockHolds` reads in a block, in its order: the block
 *  itself when it has no group; else its own key's condition when it names
 *  one, then each in `all`, then each in `any` (`block_conditions`). */
export function blockConditions(block: BlockCondition): BlockCondition[] {
  const { every, some } = blockParts(block);
  return [...every, ...some];
}

/** What a condition's value reads as when the key it names holds nothing: a
 *  reading that has not arrived, on the authored side. `NOT_ARRIVED` in
 *  condition_eval.py. */
export const NOT_ARRIVED: unique symbol = Symbol("not arrived");

/** A condition's value as `evalOperator` compares it: as written, or for one
 *  that names a key what `read` reads for it, NOT_ARRIVED when that is
 *  nothing (`read_value` in condition_eval.py). */
export function readValue(value: unknown, read: (key: string) => unknown): unknown {
  const named = referencedKey(value);
  if (named === null) return value;
  const target = read(named);
  return target === null || target === undefined ? NOT_ARRIVED : target;
}

/** `actual canonical NOT_ARRIVED`: an operator that reads no value reads
 *  `actual` alone; otherwise only not-equal, and only in the surface mode. */
function againstNotArrived(canonical: Operator, actual: unknown, mode: ConditionMode): boolean {
  if ((VALUELESS_OPERATORS as readonly string[]).includes(canonical)) return pythonTruthy(actual) === (canonical === "truthy");
  return canonical === "ne" && MODES[mode];
}

/** A value's words, as `value_words` in condition_eval.py spells them. */
function valueWords(value: unknown): string {
  return String(value);
}

const byWords = (a: unknown, b: unknown): number => {
  const x = valueWords(a);
  const y = valueWords(b);
  return x < y ? -1 : x > y ? 1 : 0;
};

/** The key of an authored map a reading picks, or null: `match_key` in
 *  condition_eval.py (the exact key, then one apart from case, then one the
 *  reading equals as a boolean or number; ties go to code point order). */
export function matchKey<K>(keys: Iterable<K>, reading: unknown): K | null {
  if (reading == null) return null;
  const candidates = [...keys].filter((key) => key != null);
  const words = valueWords(reading);
  const tiers: ((key: K) => boolean)[] = [
    (key) => valueWords(key) === words,
    (key) => valueWords(key).toLowerCase() === words.toLowerCase(),
    (key) => sameValue(reading, key),
  ];
  for (const matches of tiers) {
    const found = candidates.filter(matches).sort(byWords);
    if (found.length) return found[0];
  }
  return null;
}
