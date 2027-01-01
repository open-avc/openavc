/**
 * A control's live name: the name its device has for something, in the place
 * of the words written on the control.
 *
 * `bindings.show.label` names the state key the name is in. While that key
 * holds a name, the control is drawn as if the name were its own label (its
 * text, for a Label); while it holds none, the label shows. So a live name
 * comes exactly where a label does in every order there is: a `ui.<id>.label`
 * a script set, then a state's own words, then this.
 *
 * It is done in one place. A control is drawn from `namedDefinition`, a copy
 * of its definition whose label is the name there is, and everything that
 * falls back to a label (the button's words, a toggle's, a page nav's, a
 * caption, what a screen reader says) reads that copy and needs to know
 * nothing of names. When the name changes, the binding `followName` makes
 * puts the new one on the copy, and the panel draws the control's words again
 * (`evaluateLiveName`).
 *
 * A Dropdown's choices and a List's typed rows can each have one too, in the
 * row's own `label_key`: the copy's rows are named the same way, and
 * `followRows` keeps them so.
 *
 * `shownName` is the rule for what counts as a name, the server's own
 * (openavc/ui/live_names.py `is_name`): tests/fixtures/live_name_cases.json
 * holds the two together. The server sends, beside the key, what state does
 * not say: the name typed in the project (`typed`), which comes first, and the
 * words that are only a type and a number (`not_names`).
 *
 * A name is not a reading. While its device is away the last one stays, and
 * the control takes no mark for it.
 */

/** What a live name stands in for on each control that takes one. An Image's label is never on screen. */
const STANDS_IN_FOR = new Map([
    ['button', 'label'], ['camera_preset', 'label'], ['color_picker', 'label'], ['fader', 'label'],
    ['gauge', 'label'], ['group', 'label'], ['keypad', 'label'], ['label', 'text'], ['level_meter', 'label'],
    ['list', 'label'], ['matrix', 'label'], ['page_nav', 'label'], ['select', 'label'], ['slider', 'label'],
    ['status_led', 'label'], ['text_input', 'label'],
]);

/** Where each control with rows of its own keeps them, in the order the panel looks. */
const ROWS_OF = new Map([['select', ['options']], ['list', ['items', 'options']]]);

/** The controls that take a live name. */
export const LIVE_NAME_TYPES = [...STANDS_IN_FOR.keys()];

/** A control's live name binding, or null. A Label that shows a value has the value for its words. */
export function liveNameOf(element) {
    if (!STANDS_IN_FOR.has(element.type)) return null;
    const show = element.bindings?.show;
    if (!show?.label?.key) return null;
    return element.type === 'label' && show.value ? null : show.label;
}

/** Whether a control draws a caption: for its label, or for the name it may come to have. */
export function hasCaption(element) {
    return !!(element.label || liveNameOf(element));
}

/** Words as they are compared: no case, no punctuation, no leading zeros. */
export function plain(words) {
    const runs = String(words).toLowerCase().match(/(?:(?!\p{Nd})[\p{L}\p{N}])+|\p{Nd}+/gu) || [];
    return runs.map((run) => (/^\p{Nd}/u.test(run) ? run.replace(/^0+(?=.)/, '') : run)).join(' ');
}

/** Whether a value names something, `notNames` being the words that do not, as `plain` writes them. */
export function isName(value, notNames = []) {
    if (value === undefined || value === null || typeof value === 'boolean') return false;
    return String(value).trim() !== '' && !notNames.includes(plain(value));
}

/** The name there is to show now, or '' for none. */
export function shownName(binding, state) {
    if (binding.typed) return binding.typed;
    const value = state[binding.key];
    return isName(value, binding.not_names) ? String(value).trim() : '';
}

/** What a control is drawn from: its definition, or a copy whose words are the names there are. */
export function namedDefinition(element, state) {
    const binding = liveNameOf(element);
    const field = STANDS_IN_FOR.get(element.type);
    const rows = namedRowsField(element);
    if (!binding && !rows) return element;
    return {
        ...element,
        ...(binding && { [field]: shownName(binding, state) || element[field] || '' }),
        ...(rows && { [rows]: namedRows(element[rows], state) }),
    };
}

/** Where a control keeps the rows a person picks from, if one of them has a live name; else null. */
function namedRowsField(element) {
    return ROWS_OF.get(element.type)?.find((name) => element[name]?.some?.((row) => row?.label_key)) || null;
}

/** The rows with the names there are in place of their labels. */
function namedRows(rows, state) {
    return rows.map((row) => (row?.label_key
        ? { ...row, label: shownName({ ...row, key: row.label_key }, state) || row.label } : row));
}

/** The binding that keeps a drawn control's words the name there is; null for a control without one. */
export function followName(node, drawn, element) {
    const binding = liveNameOf(element);
    if (!binding) return null;
    const field = STANDS_IN_FOR.get(element.type);
    return {
        type: 'live_name', element: node, elementDef: drawn, binding,
        _field: field, _written: element[field] || '', _lastWords: drawn[field],
    };
}

/** The binding that keeps a drawn control's rows named; null where none has a live name, or nothing draws them again. */
export function followRows(node, drawn, element) {
    const field = namedRowsField(element);
    if (!field || !node._showRows) return null;
    return {
        type: 'live_rows', element: node, elementDef: drawn, _field: field, _written: element[field],
        binding: { _keys: element[field].flatMap((row) => row?.label_key || []) },
        _lastRows: JSON.stringify(drawn[field]),
    };
}

/** Put the names there are now on the drawn control's rows, and answer them if they are to be drawn again. */
export function takeRows(b, state) {
    const rows = namedRows(b._written, state);
    const now = JSON.stringify(rows);
    if (b._lastRows === now) return null;
    b._lastRows = now;
    b.elementDef[b._field] = rows;
    return rows;
}

/** Put the name there is now on the drawn control's definition; answers whether its words are to be drawn again. */
export function takeName(b, state) {
    const words = shownName(b.binding, state) || b._written;
    if (b._lastWords === words) return false;
    b._lastWords = words;
    b.elementDef[b._field] = words;
    return true;
}
