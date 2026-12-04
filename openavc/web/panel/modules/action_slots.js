/**
 * Where a control holds actions, as the press itself walks them.
 *
 * The panel's copy of the server's walk (`action_slots` in
 * openavc/core/ui_events.py), over the table generated from it
 * (action_slots.gen.js): the `do` lists, a press action's Off and Long Press
 * actions, each matrix destination's own route and every value_map's entries,
 * each with the interaction that runs it. Only a place a run can reach is one,
 * so an action written anywhere else is not handed out. The macro runs' claims
 * and busy mark read it (macro_runs.js). tests/test_ui_action_slots.py holds
 * those readers to the server's walk over one corpus.
 *
 * A slot hands out its actions and not where each sits: no reader here asks.
 * A press list's first entry that holds the press's settings alone names no
 * action, so it runs nothing a reader looks for.
 */

import {
    DESTINATION_ROUTE,
    DISPATCHED_INTERACTIONS,
    PRESS_HELD_ACTIONS,
    VALUE_MAP_ENTRIES,
} from './action_slots.gen.js';
import { routeMatches } from './matrix.js';

/** Whether the server reads `value` as written: not null, false, 0 or empty
 *  text, and not an empty list or object. */
function written(value) {
    if (Array.isArray(value)) return value.length > 0;
    if (value && typeof value === 'object') return Object.keys(value).length > 0;
    return !!value;
}

function isAction(value) {
    return !!value && typeof value === 'object' && !Array.isArray(value);
}

/** A list of actions, or one action written alone, as a list. */
const listed = (value) => (Array.isArray(value) ? value : [value]);

/** A slot: where it is written, what runs it, and the actions it holds. */
const slot = (kind, interaction, entries) => ({ kind, interaction, actions: entries.filter(isAction) });

/** The press action's held actions a run can reach: each read from the first
 *  press action with the field, whatever its value, when the control has no
 *  list of its own for the interaction that runs it. */
function heldSlots(doMap) {
    if (!written(doMap.press)) return [];
    const entries = listed(doMap.press);
    return Object.entries(PRESS_HELD_ACTIONS).flatMap(([field, interaction]) => {
        const holder = entries.find((entry) => isAction(entry) && Object.prototype.hasOwnProperty.call(entry, field));
        if (!holder || written(doMap[interaction])) return [];
        return [slot(field, interaction, [holder[field]])];
    });
}

/** Each matrix destination's own route a route can reach: one on the first
 *  row its value routes to. The panel is served the destinations resolved. */
function destinationSlots(element) {
    if (element.type !== 'matrix') return [];
    const rows = element.matrix_config?.destinations;
    if (!Array.isArray(rows)) return [];
    return rows.flatMap((row, place) => {
        if (!isAction(row) || !Array.isArray(row[DESTINATION_ROUTE])) return [];
        const first = rows.findIndex((other) => isAction(other) && routeMatches(other.value, row.value));
        return first === place ? [slot(DESTINATION_ROUTE, 'route', row[DESTINATION_ROUTE])] : [];
    });
}

/** The entries of each value_map action `held` holds, by value as text. */
function mapSlots(held) {
    return held.actions.flatMap((action) => {
        const mapped = action.action === 'value_map' ? action[VALUE_MAP_ENTRIES] : null;
        if (!isAction(mapped)) return [];
        return Object.keys(mapped).sort().map((key) => slot(VALUE_MAP_ENTRIES, held.interaction, [mapped[key]]));
    });
}

/**
 * The places `element` holds actions, each with what runs it: the `do` lists
 * in `DISPATCHED_INTERACTIONS` order, then the press action's held actions,
 * then each matrix destination's own route, then every value_map's entries,
 * wherever the value_map sits. `element` is a control as the panel is served it.
 */
export function actionSlots(element) {
    const doValue = element?.bindings?.do;
    const doMap = isAction(doValue) ? doValue : {};
    const slots = DISPATCHED_INTERACTIONS
        .filter((name) => written(doMap[name]))
        .map((name) => slot('do', name, listed(doMap[name])));
    slots.push(...heldSlots(doMap), ...destinationSlots(element));
    // Grows as it goes: a value_map inside a value_map's entry.
    for (let i = 0; i < slots.length; i++) slots.push(...mapSlots(slots[i]));
    return slots;
}
