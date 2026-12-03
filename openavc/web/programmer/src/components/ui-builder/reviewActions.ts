/**
 * A `do` action nothing runs.
 *
 * Mirrors "What a `do` action can be called" in openavc/ui/page_review.py.
 */

import type { UIElement } from "../../api/types";
import { DISPATCHED_ACTIONS, MACRO_ONLY_ACTIONS } from "../../api/uiBindingReach.gen";
import { settingsFirst } from "../shared/buttonBindingHelpers";
import { isPlainObject } from "./authoredValues";
import { NESTED_ACTION_FIELDS } from "./bindingActions";
import { resolveMatrixAxis } from "./matrixModel";
import type { ReviewFinding } from "./reviewFinding";
import { matrixEntryName } from "./reviewMatrix";

// Mirrors do_action_findings in openavc/ui/page_review.py. The other half of the
// same silence: `bindingFindings` (reviewBindings.ts) answers whether this type's renderer
// READS a show slot, this answers whether the runtime DISPATCHES a do action.
// Both closed sets are generated from the modules that own them, so a new
// action name or a new macro step arrives here without anyone typing it.

type ActionEntry = [string, Record<string, unknown>];

/** One action and everything nested inside it, each with its own path. */
function walkAction(path: string, action: unknown): ActionEntry[] {
  if (!isPlainObject(action)) return [];
  const found: ActionEntry[] = [[path, action]];
  for (const field of NESTED_ACTION_FIELDS) {
    found.push(...walkAction(`${path}.${field}`, action[field]));
  }
  const mapped = action.map;
  if (action.action === "value_map" && isPlainObject(mapped)) {
    // Sorted, because this side hoists integer-like keys to the front of an
    // object whatever the order they were written in, and the Python side
    // walks them as authored. See the comment on the Python twin.
    for (const value of Object.keys(mapped).sort()) {
      found.push(...walkAction(`${path}.map.${value}`, mapped[value]));
    }
  }
  return found;
}

/** Every action dict under `do`, with the path a reader can go and edit. A
 *  press's first entry that holds the press's settings alone
 *  (`settingsFirst`) is no action: the runtime runs what it holds and not
 *  the entry, so only what it holds is handed out. */
function actionEntries(do_: Record<string, unknown>): ActionEntry[] {
  const found: ActionEntry[] = [];
  for (const [interaction, binding] of Object.entries(do_)) {
    const entries: unknown[] = Array.isArray(binding) ? binding : [binding];
    const walked = entries.map((entry) => walkAction(`do.${interaction}`, entry));
    if (settingsFirst(interaction, entries)) walked[0] = walked[0].slice(1);
    found.push(...walked.flat());
  }
  return found;
}

/** The same walk over a matrix row that overrides the element's do.route. */
function destinationRouteEntries(el: UIElement): ActionEntry[] {
  if (el.type !== "matrix") return [];
  const config = (el as unknown as Record<string, unknown>).matrix_config;
  if (!isPlainObject(config)) return [];
  const found: ActionEntry[] = [];
  for (const entry of resolveMatrixAxis(config, "destinations")) {
    if (!Array.isArray(entry.route)) continue;
    const named = matrixEntryName(entry);
    for (const action of entry.route) {
      found.push(...walkAction(`do.route for '${named}'`, action));
    }
  }
  return found;
}

/**
 * Every action this element can run, each with the path a reader can go and
 * edit: its own `do` first, then each matrix row's override of `do.route`. A new
 * place an action lives is added here. Mirrors `_element_actions` in
 * page_review.py.
 */
export function elementActions(el: UIElement): ActionEntry[] {
  const do_ = ((el.bindings ?? {}) as Record<string, unknown>).do;
  const entries = isPlainObject(do_) ? actionEntries(do_) : [];
  return [...entries, ...destinationRouteEntries(el)];
}

/** The names a binding action can have, as a sentence lists them. */
const BINDING_ACTIONS_SAID = [...DISPATCHED_ACTIONS].sort().join(", ");

/**
 * What the action at `path` is, said after "has", when no branch of the
 * runtime takes it. The middle case is why the sentence is worth reading: a
 * macro step is the natural wrong guess, and how to reach one is the fix.
 * Mirrors `_why_nothing_runs` in page_review.py.
 */
function whyNothingRuns(path: string, action: string): string {
  if (!action) return `a ${path} entry with no action, so nothing runs when it fires.`;
  if (MACRO_ONLY_ACTIONS.includes(action)) {
    return (
      `${path} action '${action}', which is a macro step and not a binding action, ` +
      `so nothing runs when it fires. Put it in a macro and call that one with ` +
      `action 'macro'.`
    );
  }
  return `${path} action '${action}', which nothing dispatches, so nothing runs when it fires.`;
}

/**
 * Actions the runtime has no branch for, so the interaction does nothing.
 *
 * The chain in `ui_events.execute_action` ends with the names it knows
 * (`DISPATCHED_ACTIONS`); anything else reaches no branch. Nothing rejected it on the way in and --
 * until this shipped alongside the runtime's own warning -- nothing logged it
 * either, so a control authored with a retired spelling drew perfectly, took
 * the press, and did nothing at all.
 */
export function doActionFindings(el: UIElement): ReviewFinding[] {
  const findings: ReviewFinding[] = [];
  for (const [path, def] of elementActions(el)) {
    const action = typeof def.action === "string" ? def.action : "";
    if (DISPATCHED_ACTIONS.includes(action)) {
      findings.push(...refusedEmit(el, path, def));
      continue;
    }
    findings.push({
      elementId: el.id,
      kind: "binding_not_dispatched",
      message:
        `${el.id} (${el.type}) has ${whyNothingRuns(path, action)} A binding action is ` +
        `one of: ${BINDING_ACTIONS_SAID}.`,
      key: `binding_not_dispatched|${el.id}|${path}|${action}`,
    });
  }
  return findings;
}


// The platform's own namespace, and the one a project names its events in.
// Mirrors check_project_emit in openavc/core/event_bus.py, sentence for
// sentence; the parity corpus holds the two together.
const PLATFORM_EVENT_PREFIX = "system.";
const OWN_EVENT_PREFIX = "custom.";

/** The runtime's refusal of an event a project may not send, or null. */
function refusedEmitSentence(event: unknown): string | null {
  if (typeof event !== "string") return null;
  const name = event.trim();
  if (!name.toLowerCase().startsWith(PLATFORM_EVENT_PREFIX)) return null;
  const own = OWN_EVENT_PREFIX + name.slice(PLATFORM_EVENT_PREFIX.length);
  return (
    `Event '${event}' is not sent: names starting with '${PLATFORM_EVENT_PREFIX}' are ` +
    `OpenAVC's own. Name this event '${own}'.`
  );
}

/**
 * An Emit Event naming one of the platform's own events, which the runtime
 * refuses, in its sentence. Mirrors `_refused_emit` in page_review.py.
 */
function refusedEmit(el: UIElement, path: string, def: Record<string, unknown>): ReviewFinding[] {
  if (def.action !== "event.emit") return [];
  const refused = refusedEmitSentence(def.event);
  if (!refused) return [];
  return [{
    elementId: el.id,
    kind: "event_not_sent",
    message:
      `${el.id} (${el.type}) has ${path} action 'event.emit', so nothing runs when it ` +
      `fires. ${refused}`,
    key: `event_not_sent|${el.id}|${path}`,
  }];
}
