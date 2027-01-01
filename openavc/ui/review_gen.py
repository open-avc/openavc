"""Render the binding-reach tables into the Programmer IDE's types.

Produces ``openavc/web/programmer/src/api/uiBindingReach.gen.ts`` from
``HONORED_SHOW_SLOTS``, the per-state tables, the look table (``LOOK_FORMS``)
and the content table (``INERT_WITHOUT``) in ``page_review.py``. Data
only -- the rows, not the arithmetic over them -- so the Builder and the AI door
answer "does this element type's renderer read this binding" from one table.

Generated rather than hand-mirrored on purpose. The table is not a design
decision anyone can re-derive by reading it: it is what each render function in
``openavc/web/panel/panel.js`` actually looks at, eighteen types wide, and
``tests/test_ui_page_review_mirrors.py`` re-derives the Python side from the
renderer itself. A hand-written TypeScript copy would be a third version of a
fact that already has two, and the failure it produces is silent -- a confident
warning about a binding that works, or silence about one that does nothing.

It also carries the table of where a control holds actions
(``core/ui_events.py``: ``DISPATCHED_INTERACTIONS``, ``PRESS_HELD_ACTIONS``,
``DESTINATION_ROUTE``, ``VALUE_MAP_ENTRIES``), which the Builder's walk of a
control's actions (``bindingActions.ts`` ``actionSlots``) reads, and writes
the same table on its own for the panel
(``openavc/web/panel/modules/action_slots.gen.js``), whose walk
(``modules/action_slots.js``) the macro runs' claims and busy mark read.

Run:  python -m openavc.ui.review_gen
A test compares each committed file against a fresh render, so editing the
tables without regenerating (or hand-editing an artifact) fails CI.
"""

from __future__ import annotations

import json
from dataclasses import asdict

from openavc.ui.page_references import NAVIGATION_SENTINELS
from openavc.ui.matrix_model import PANEL_WRITABLE_PREFIXES
from openavc.ui.page_review import (
    HONORED_PROPERTIES,
    HONORED_SHOW_SLOTS,
    INERT_WITHOUT,
    LOOK_FORMS,
    MACRO_ONLY_ACTIONS,
    MATRIX_CONFIG_KEYS,
    SHOW_SLOTS,
    STATE_ICON_TYPES,
    STATE_IMAGE_TYPES,
    STATE_LABEL_TYPES,
    STRUCTURAL_PROPERTIES,
)
from openavc.core.ui_events import (
    DESTINATION_ROUTE,
    DISPATCHED_ACTIONS,
    DISPATCHED_INTERACTIONS,
    PRESS_HELD_ACTIONS,
    VALUE_MAP_ENTRIES,
)
from openavc.utils.generated import write_artifacts

ARTIFACT = "openavc/web/programmer/src/api/uiBindingReach.gen.ts"
PANEL_ARTIFACT = "openavc/web/panel/modules/action_slots.gen.js"

#: The committed files.
ARTIFACTS = (ARTIFACT, PANEL_ARTIFACT)

BANNER = """\
// GENERATED FILE - DO NOT EDIT.
// Rendered from the binding-reach tables (openavc/ui/page_review.py).
// Regenerate with:  python -m openavc.ui.review_gen
// A test compares this file against a fresh render, so hand edits fail CI.
//
// `show` accepts the same four slots for every element type, and each render
// function in openavc/web/panel/panel.js reads only some of them. A slot the renderer
// never looks at is silently inert: the element draws, the state key resolves,
// and the thing the author asked for simply never happens. That is how a label
// ended up carrying ONLINE / OFFLINE state text the panel has no code to draw.
//
// `visible_when` is absent on purpose -- it is registered for every element
// from the page tree, so it is honored everywhere and is never worth a warning.

"""

TYPES = """\
/** Which `show` slots each element type's renderer actually reads. */
export const HONORED_SHOW_SLOTS: Record<string, string[]> =
%(honored)s;

/**
 * Types whose `look` binding renders per-state TEXT.
 *
 * Everything else that reads `look` takes colour from it and no words -- a
 * status LED tints its dot, a select styles its options, an image swaps its
 * picture -- so a `states[].label` on those never appears anywhere.
 */
export const STATE_LABEL_TYPES: string[] = %(state_labels)s;

/**
 * Types whose `look` binding renders a per-state ICON -- a smaller set again.
 *
 * A state's appearance is applied as style, and an icon is content: something
 * has to rebuild the icon+text layout for it to appear, and only the button's
 * evaluator does. A label draws its own `icon` and ignores one named by a state.
 */
export const STATE_ICON_TYPES: string[] = %(state_icons)s;

/**
 * Types whose `look` binding renders a per-state PICTURE (a state's
 * `button_image`): artwork on a button or camera preset, the picture itself on
 * an image. Anywhere else one is stored and never seen.
 */
export const STATE_IMAGE_TYPES: string[] = %(state_images)s;

/**
 * Where a look keeps what it draws for each state, in either of its two forms.
 *
 * A `states` map holds one entry per state, under its name. Without one, the
 * look is in its on/off form: two halves, each an entry (`style_active`) with
 * its words beside it (`label_active`), drawn over the entry's own. `carries`
 * is what an entry holds, and the field it is written in. The panel's
 * modules/looks.js reads a look this way; reviewLooks.ts reads this table.
 */
export const LOOK_FORMS = %(look_forms)s as const;

/**
 * Controls that are inert without one particular thing, and what else gives it.
 *
 * Each row is the property holding what the control draws (`prop`), the `show`
 * slots whose reading the panel draws in its place (`slots`), what a look
 * carries that the panel draws in its place (`look`, a key of
 * `LOOK_FORMS.carries`), and what to set the property to (`remedy`). Anything
 * else draws an empty box: no image source, no page to go to, no text, no
 * options.
 */
export const INERT_WITHOUT: Record<
  string,
  { prop: string; slots: string[]; look: keyof typeof LOOK_FORMS.carries | null; remedy: string }
> = %(inert_without)s;

/** The slots worth naming in a message, in the order a reader expects them. */
export const REVIEWED_SHOW_SLOTS = %(reviewed_slots)s as const;

/**
 * Which element PROPERTIES each type's renderer actually reads.
 *
 * The same problem as the slot table, one level out. Every optional field on
 * UIElement is settable on every type and the loader keeps all of them; each
 * renderer reads a handful. `label` is the sharp case -- nearly every renderer
 * draws it, and the `label` element is the one that does not (it draws `text`).
 */
export const HONORED_PROPERTIES: Record<string, string[]> =
%(properties)s;

/**
 * Fields that belong to every element and are read by something other than a
 * renderer, so no per-type table can vouch for them.
 *
 * `hidden` is here for the master-element case: on a page element it is
 * per-layout, but a master belongs to no layout and the panel reads it off the
 * element, so warning about it would fire on the correct spelling.
 */
export const STRUCTURAL_PROPERTIES: string[] = %(structural)s;

/**
 * Every key the matrix renderer reads out of `matrix_config`.
 *
 * That property is a bare dict at every layer -- no schema, no validation -- so
 * this table is the only thing that knows the shape. `route_key_pattern` is the
 * one with no default: without it no crosspoint ever lights.
 */
export const MATRIX_CONFIG_KEYS: string[] = %(matrix_keys)s;

/**
 * The state-key prefixes an unauthenticated panel may write.
 *
 * Which is what a destination's `lock_key` has to be under, because a lock a
 * panel cannot write is a lock nothing can engage. Mirrors
 * PANEL_WRITABLE_PREFIXES in openavc/core/state_store.py.
 */
export const MATRIX_PANEL_WRITABLE_PREFIXES: string[] = %(panel_prefixes)s;

/**
 * Navigation targets that are not page ids and never will be.
 *
 * The panel resolves both itself: `$back` dismisses an open overlay or pops the
 * page history, `$dismiss` closes an overlay and nothing else. A validator that
 * does not know them reports the documented spelling as a dangling page, and
 * believing it means hardcoding a page id into a confirm dialog's Cancel
 * button -- which makes the dialog single-use.
 */
export const NAVIGATION_SENTINELS = new Set(%(sentinels)s);

/**
 * Every action name a `do.<interaction>` binding can carry.
 *
 * The chain in openavc/core/ui_events.py dispatches exactly these; a name outside
 * the set reaches no branch, so the panel sends the interaction and nothing
 * runs at all. Which is why it is generated rather than typed here: a fifth
 * copy of a closed set is how `navigate` outlived `ui.navigate`.
 */
export const DISPATCHED_ACTIONS: string[] = %(actions)s;

/**
 * Macro steps that are NOT binding actions.
 *
 * Four names are both, so the two vocabularies read like one and these are the
 * natural wrong guess. Worth naming separately because "that is a macro step,
 * put it in a macro" is a fix and "no such action" is not.
 */
export const MACRO_ONLY_ACTIONS: string[] = %(macro_only)s;

/**
 * Where a control holds actions (openavc/core/ui_events.py `action_slots`).
 *
 * The interactions the server runs a `do` list for, in the order the walk
 * hands their lists out; the fields a press action holds an action in, each
 * with the interaction that runs it; the field a matrix destination's own
 * route is written in; and the field a value_map's entries are.
 */
export const DISPATCHED_INTERACTIONS: string[] = %(interactions)s;
export const PRESS_HELD_ACTIONS: Record<string, string> = %(held)s;
export const DESTINATION_ROUTE = %(destination_route)s;
export const VALUE_MAP_ENTRIES = %(value_map_entries)s;
"""


PANEL_SLOTS = """\
// GENERATED FILE - DO NOT EDIT.
// Rendered from where a control holds actions (openavc/core/ui_events.py).
// Regenerate with:  python -m openavc.ui.review_gen
// A test compares this file against a fresh render, so hand edits fail CI.
//
// The interactions the server runs a `do` list for, in the order the walk
// hands their lists out; the fields a press action holds an action in, each
// with the interaction that runs it; the field a matrix destination's own
// route is written in; and the field a value_map's entries are. The panel's
// walk of a control's actions (modules/action_slots.js) reads them.

export const DISPATCHED_INTERACTIONS = %(interactions)s;
export const PRESS_HELD_ACTIONS = %(held)s;
export const DESTINATION_ROUTE = %(destination_route)s;
export const VALUE_MAP_ENTRIES = %(value_map_entries)s;
"""


def _slot_table() -> dict[str, str]:
    """Where a control holds actions, written for either file."""
    return {
        "interactions": json.dumps(list(DISPATCHED_INTERACTIONS), ensure_ascii=False),
        "held": json.dumps(PRESS_HELD_ACTIONS, ensure_ascii=False),
        "destination_route": json.dumps(DESTINATION_ROUTE),
        "value_map_entries": json.dumps(VALUE_MAP_ENTRIES),
    }


def render(artifact: str = ARTIFACT) -> str:
    """One committed file: the Builder's tables, or the panel's slot table."""
    if artifact == PANEL_ARTIFACT:
        return PANEL_SLOTS % _slot_table()
    assert artifact == ARTIFACT, artifact
    honored = json.dumps(
        {name: sorted(slots) for name, slots in HONORED_SHOW_SLOTS.items()},
        indent=2,
        ensure_ascii=False,
    )
    return BANNER + TYPES % {
        "honored": honored,
        "state_labels": json.dumps(sorted(STATE_LABEL_TYPES), ensure_ascii=False),
        "state_icons": json.dumps(sorted(STATE_ICON_TYPES), ensure_ascii=False),
        "state_images": json.dumps(sorted(STATE_IMAGE_TYPES), ensure_ascii=False),
        "look_forms": json.dumps(asdict(LOOK_FORMS), indent=2, ensure_ascii=False),
        "inert_without": json.dumps(
            {name: asdict(rule) for name, rule in INERT_WITHOUT.items()},
            indent=2,
            ensure_ascii=False,
        ),
        "reviewed_slots": json.dumps(list(SHOW_SLOTS)),
        "properties": json.dumps(
            {name: sorted(props) for name, props in HONORED_PROPERTIES.items()},
            indent=2,
            ensure_ascii=False,
        ),
        "structural": json.dumps(sorted(STRUCTURAL_PROPERTIES), ensure_ascii=False),
        "matrix_keys": json.dumps(sorted(MATRIX_CONFIG_KEYS), ensure_ascii=False),
        "panel_prefixes": json.dumps(list(PANEL_WRITABLE_PREFIXES), ensure_ascii=False),
        "sentinels": json.dumps(sorted(NAVIGATION_SENTINELS), ensure_ascii=False),
        "actions": json.dumps(sorted(DISPATCHED_ACTIONS), ensure_ascii=False),
        "macro_only": json.dumps(sorted(MACRO_ONLY_ACTIONS), ensure_ascii=False),
        **_slot_table(),
    }


def main() -> int:
    return write_artifacts(ARTIFACTS, render)


if __name__ == "__main__":
    raise SystemExit(main())
