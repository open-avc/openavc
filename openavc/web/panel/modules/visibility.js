/**
 * Whether a control is shown: its `ui.<id>.visible` override while one is
 * set, else its `visible_when`, read once when the control is drawn and held
 * against state on every pass. THE rule, and its one writer (`drawShown`):
 * the override's row in modules/overrides.js and the visible_when binding
 * both draw through it, on the node the visible_when governs, so an override
 * wins against a visible_when on an aspect-locked control too.
 *
 * A `visible_when` is a condition block: one condition, or an `all:` group
 * (every condition holds), an `any:` group (one does) or both, with or
 * without a key of its own beside them, and it holds when every part present
 * holds (`blockHolds` in modules/compare.js, the server's `block_holds`). A
 * condition is `{ key, operator, value }`, `eq` when it names no operator,
 * and an operator nobody knows never holds.
 *
 * How each operator compares is the server's rule (core/condition_eval.py),
 * through the panel's copy of it, modules/compare.js, in the surface mode: a
 * reading that has not arrived is unequal to every value, so a control shown
 * while `power != on` shows before the projector reports. A value that names
 * a key (`$var.wanted`) compares with what that key holds, and a change to
 * that key draws the control again too.
 *
 * The rule worth knowing before changing anything here: the operator
 * spellings are a contract. The page review (ui/page_review.py) and the
 * Builder's (reviewStacking.ts) reason about which spellings the panel
 * evaluates and what each one means, and tests/test_ui_page_review_mirrors.py
 * runs OPERATORS here and holds the reviews' sets to them; the binding
 * check the AI's doors ask (ui/page_structure.py) and the Builder's Validate take every
 * spelling the platform's list holds, and Validate names any other. A new
 * spelling goes into those too. No panel state, and one DOM write, drawShown's.
 */

import {
    OPERATOR_SPELLINGS, SURFACE, blockConditions, blockHolds, conditionKeys, evalOperator, readValue,
} from './compare.js';

/** Each operator spelling a condition may use, and the operator it names. */
export const OPERATORS = OPERATOR_SPELLINGS;

/** Whether `actual op target` holds; an operator not in OPERATORS never does. */
export function conditionHolds(op, actual, target) {
    return evalOperator(op, actual, target, SURFACE);
}

/**
 * The visibility a control's `visible_when` asks for: its block, and the keys
 * every part of it reads (`_keys`, which say which state changes draw it
 * again). Null for a control with none.
 */
export function visibilityOf(element) {
    const vw = element.bindings?.show?.visible_when;
    if (!vw) return null;
    const keys = [...new Set(blockConditions(vw).flatMap((c) => conditionKeys(c || {})))];
    return { block: vw, _keys: keys };
}

/** Whether a control with this visibility is shown while state reads `state`. */
export function isShown(visibility, state) {
    const read = (key) => state[key];
    const check = (cond) => evalOperator(cond.operator || 'eq', read(cond.key), readValue(cond.value, read), SURFACE);
    return blockHolds(visibility.block, check);
}

/** The `ui.<id>.visible` override state holds for a control; none for a control with no id. */
export function visibleOverride(element, state) {
    return element?.id ? state[`ui.${element.id}.visible`] : undefined;
}

/**
 * Whether a control shows now. Its `ui.<id>.visible` override (`override`;
 * undefined or null is none set) decides while one is set, over its
 * visible_when: false, or the word "false", hides it, and any other value
 * shows it. With none set its visibility (visibilityOf) decides, and a
 * control with neither shows.
 */
export function shownNow(override, visibility, state) {
    if (override !== undefined && override !== null) return !(override === false || override === 'false');
    return visibility ? isShown(visibility, state) : true;
}

/**
 * Show or hide a control: the one writer of whether it shows. `node` is the
 * one its visible_when is registered on, the placement box of an
 * aspect-locked control (placedNodeOf in modules/layout.js), else the control
 * itself. Shown is no display of its own, so the stylesheet's stands. Hidden
 * is an important none: the project stylesheet is raised to important
 * (modules/stylesheet.js), and a class that sets display would otherwise keep
 * a hidden control on screen.
 */
export function drawShown(node, override, visibility, state) {
    if (shownNow(override, visibility, state)) node.style.removeProperty('display');
    else node.style.setProperty('display', 'none', 'important');
}
