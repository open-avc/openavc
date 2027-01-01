// Pure cross-reference helpers for the Variables / Device States sub-tabs.
// Extracted from variablesShared.tsx so the binding-scan + glob logic can be
// unit-tested without React/lucide. See tests/test_variables_shared_helpers.py.

import type { UIElement } from "../../api/types";
import { globMatch } from "../../components/shared/globPattern";
import { namedRows } from "../../components/ui-builder/liveName";
import { shownKeys } from "./keysRead";

/**
 * Normalize an event-binding slot (press/release/change) to a list of action
 * objects. The UI authors these as arrays of actions (PressBindingEditor), but
 * legacy projects and the panel runtime also accept a single action object, so
 * we accept both shapes.
 */
function asActionList(binding: unknown): Record<string, any>[] {
  if (Array.isArray(binding)) return binding as Record<string, any>[];
  if (binding && typeof binding === "object") return [binding as Record<string, any>];
  return [];
}

// Every do.<interaction> that holds an action list (matches the runtime).
const DO_INTERACTIONS = [
  "press", "release", "hold", "change", "brightness", "submit", "select",
  "route", "audio_route", "mute_route", "audio_mute_route",
];

/** What a control reads state from: its bindings, and the live names of its own rows. */
type ScannedControl = Pick<UIElement, "bindings" | "options" | "items">;

/** The key of each of a control's rows with a live name, with where it is said. */
function rowNameKeys(control: ScannedControl): [string, string][] {
  return namedRows(control).map(([list, key]) => [key, list === "options" ? "Live name of an option" : "Live name of an item"]);
}

/** Scan a control for var.* references. */
export function scanControlForVars(control: ScannedControl, onFound: (varId: string, detail: string) => void) {
  scanBindingForVars(control.bindings, onFound);
  rowNameKeys(control)
    .filter(([key]) => key.startsWith("var."))
    .forEach(([key, detail]) => onFound(key.slice(4), detail));
}

/** Scan a control for ALL state key references (not just var.*). */
export function scanControlForAllKeys(control: ScannedControl, onFound: (key: string, detail: string) => void) {
  scanBindingForAllKeys(control.bindings, onFound);
  rowNameKeys(control).forEach(([key, detail]) => onFound(key, detail));
}

/** Scan an element's bindings for var.* references. */
export function scanBindingForVars(
  bindings: Record<string, unknown>,
  onFound: (varId: string, detail: string) => void,
) {
  if (!bindings) return;
  const show = (bindings.show || {}) as Record<string, any>;
  const doMap = (bindings.do || {}) as Record<string, any>;

  shownKeys(show)
    .filter(([key]) => key.startsWith("var."))
    .forEach(([key, detail]) => onFound(key.slice(4), detail));

  for (const eventType of DO_INTERACTIONS) {
    for (const action of asActionList(doMap[eventType])) {
      if (action.action === "state.set" && typeof action.key === "string" && action.key.startsWith("var.")) {
        onFound(action.key.slice(4), `${eventType} → Set Variable`);
      }
      if (action.action === "value_map" && action.map) {
        const actionMap = action.map as Record<string, any>;
        for (const [optVal, subAction] of Object.entries(actionMap)) {
          if (subAction?.action === "state.set" && typeof subAction.key === "string" && subAction.key.startsWith("var.")) {
            onFound(subAction.key.slice(4), `${eventType} → ${optVal} → Set Variable`);
          }
        }
      }
    }
  }
}

/** Scan an element's bindings for ALL state key references (not just var.*). */
export function scanBindingForAllKeys(
  bindings: Record<string, unknown>,
  onFound: (key: string, detail: string) => void,
) {
  if (!bindings) return;
  const show = (bindings.show || {}) as Record<string, any>;
  const doMap = (bindings.do || {}) as Record<string, any>;

  shownKeys(show).forEach(([key, detail]) => onFound(key, detail));

  for (const eventType of DO_INTERACTIONS) {
    for (const action of asActionList(doMap[eventType])) {
      if (action.action === "state.set" && typeof action.key === "string") {
        onFound(action.key, `${eventType} → Set state`);
      }
      if (action.action === "value_map" && action.map) {
        const actionMap = action.map as Record<string, any>;
        for (const [optVal, subAction] of Object.entries(actionMap)) {
          if (subAction?.action === "state.set" && typeof subAction.key === "string") {
            onFound(subAction.key, `${eventType} → ${optVal} → Set state`);
          }
        }
      }
    }
  }
}

/**
 * Return every candidate key matched by a wildcard pattern (e.g. "device.*").
 * Used so a wildcard script reference can annotate device state keys that only
 * it touches — those keys aren't seeded into the usage map by macros/UI, so they
 * must be matched against the known device-key set, not just the seeded keys.
 */
export function collectWildcardMatches(pattern: string, candidateKeys: Iterable<string>): string[] {
  const out: string[] = [];
  for (const key of candidateKeys) {
    if (globMatch(pattern, key)) out.push(key);
  }
  return out;
}

// Built-in macro action types whose step `params` the runtime does NOT resolve
// `$var` references in. Every OTHER action — `device.command`, `group.command`,
// and any plugin-registered action — has its `params` passed through the macro
// engine's `_resolve_params` (openavc/core/macro_steps.py: the device.command,
// group.command and plugin-action steps), so a `$var.<name>` inside those
// params is live at runtime.
const NON_PARAM_MACRO_ACTIONS = new Set([
  "delay",
  "state.set",
  "event.emit",
  "macro",
  "conditional",
  "wait_until",
  "ui.navigate",
  "ui.subpage",
]);

/**
 * True when a macro step's `params` object carries runtime-resolved `$var`
 * references — i.e. device/group commands and plugin-action steps. The variable
 * rename rewrite and the "Used By" scan both gate on this, so a variable
 * referenced only from a plugin-action param is rewritten/counted instead of
 * being silently left dangling (rename) or under-counted (usage panel).
 */
export function stepParamsResolveVars(action: string | undefined | null): boolean {
  return !!action && !NON_PARAM_MACRO_ACTIONS.has(action);
}
