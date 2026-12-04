/**
 * What a look keeps for each state, in either of its two forms.
 *
 * Read off the generated look table (LOOK_FORMS, uiBindingReach.gen.ts), the
 * same way the AI side reads it: a `states` map, or, without one, the on/off
 * form's two halves, whose words beside the entry are drawn over the entry's
 * own. Every check that reads a look (its words, its icons, its pictures, and
 * whether it gives a control its text) asks this.
 *
 * Mirrors `look_carried` and `look_in_states_form` in openavc/ui/page_review.py.
 */

import { LOOK_FORMS } from "../../api/uiBindingReach.gen";
import { isPlainObject } from "./authoredValues";

/** What a look's entry carries per state: `words`, `icon`, `picture`. */
export type LookCarried = keyof typeof LOOK_FORMS.carries;

type LookHalf = (typeof LOOK_FORMS.halves)[number];

/** Whether a look keeps its states in a `states` map rather than in its on/off halves. */
export function lookInStatesForm(look: Record<string, unknown>): boolean {
  return isPlainObject(look[LOOK_FORMS.states]);
}

/**
 * Each state of a look that carries `carried`, with what it carries: the
 * `states` map's, sorted by name, else the on/off form's two halves, in order.
 *
 * Words count when present, even empty: an empty label blanks the text. An
 * icon or a picture counts only when set, because an empty one draws the
 * control's own.
 */
export function lookCarried(look: Record<string, unknown>, carried: LookCarried): [string, unknown][] {
  const field = LOOK_FORMS.carries[carried];
  const states = look[LOOK_FORMS.states];
  const sides: [string, unknown][] = isPlainObject(states)
    ? Object.entries(states)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .map(([name, entry]) => [name, entryField(entry, field)])
    : LOOK_FORMS.halves.map((half) => [half.name, halfCarries(look, half, carried)]);
  return carried === "words"
    ? sides.filter(([, value]) => value !== undefined && value !== null)
    : sides.filter(([, value]) => !!value);
}

/** Which states of a look carry `carried`, by name. */
export function lookStatesCarrying(look: Record<string, unknown>, carried: LookCarried): string[] {
  return lookCarried(look, carried).map(([name]) => name);
}

function entryField(entry: unknown, field: string): unknown {
  return isPlainObject(entry) ? entry[field] : undefined;
}

/** What one on/off half carries: its words beside the entry over the entry's own. */
function halfCarries(look: Record<string, unknown>, half: LookHalf, carried: LookCarried): unknown {
  const beside = carried === "words" ? look[half.words] : undefined;
  if (beside !== undefined && beside !== null) return beside;
  return entryField(look[half.entry], LOOK_FORMS.carries[carried]);
}
