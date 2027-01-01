/**
 * The state keys a control, a macro step, a trigger and a plugin's settings
 * read, each with the words the Variables view's Used By list says it in:
 * what Delete Unused counts as a use. A condition reads its own key and the
 * key its value names (`$var.wanted`, `conditionKeys`); a value its operator
 * does not read names nothing. A plugin setting typed as a state key reads
 * the key it holds (`cloud/tools/key_reads.py` `plugin_settings_reading` is
 * the AI's copy).
 */

import type { ElementGrant, MacroStep, ProjectConfig, TriggerConfig } from "../../api/types";
import type { PluginSetting } from "../../api/pluginReferences";
import { conditionKeys, readsNoValue, referencedKey } from "../../api/conditionEval";
import { ANY_CHANGE } from "../../api/conditionOperators.gen";
import type { ViewId } from "../../components/layout/Sidebar";
import type { FocusTarget } from "../../store/navigationStore";

/** A control's `show` bindings, by slot. */
type ShowBindings = Record<string, any>;

/** The keys a control's `visible_when` reads: each condition's own key and
 *  the key its value names (`conditionKeys`), under `all`, under `any` and
 *  beside them, each once. */
function visibilityKeys(show: ShowBindings): string[] {
  const vw = show.visible_when;
  if (!vw || typeof vw !== "object") return [];
  const conditions = [...(Array.isArray(vw.all) ? vw.all : []), ...(Array.isArray(vw.any) ? vw.any : []), vw];
  const keys = conditions.flatMap((c: unknown) => (c && typeof c === "object" ? conditionKeys(c) : []));
  return [...new Set(keys)];
}

/** The slots that show one key, and what the Used By list calls each. */
const SHOWN_AS = [
  ["value", "Value source"],
  ["brightness", "Brightness source"],
  ["look", "Appearance binding"],
  ["label", "Live name"],
] as const;

/** The state keys a control shows from, each with where it is said: its
 *  values, its appearance, then every key its visibility reads. */
export function shownKeys(show: ShowBindings): [string, string][] {
  const found: [string, string][] = [];
  for (const [slot, detail] of SHOWN_AS) {
    const key = show[slot]?.key;
    if (typeof key === "string" && key) found.push([key, detail]);
  }
  return [...found, ...visibilityKeys(show).map((key): [string, string] => [key, "Visibility condition"])];
}

/** The keys a step's conditions compare with (a value that names a key,
 *  `$var.wanted`; `referencedKey`), each with where it is said: its Skip If,
 *  then a Conditional's or a Wait Until's own condition. */
export function comparedWith(step: MacroStep): [string, string][] {
  const own = step.action === "conditional" ? "Conditional condition" : "Wait Until condition";
  return [
    ...namedKey(step.skip_if, "Skip-if guard: compared with"),
    ...namedKey(step.condition, `${own}: compared with`),
  ];
}

/** The key a condition's value names, with where it is said; none for a
 *  value written as itself or one its operator does not read. */
function namedKey(
  cond: { operator?: string | null; value?: unknown } | undefined,
  where: string,
  place?: "state_trigger",
): [string, string][] {
  if (!cond || readsNoValue(cond.operator ?? "eq", place)) return [];
  const named = referencedKey(cond.value);
  return named ? [[named, where]] : [];
}

/** The keys a trigger's guards, and a State Change trigger's own value,
 *  compare with, each with where it is said. */
function triggerComparedWith(trigger: TriggerConfig): [string, string][] {
  const guards = (trigger.conditions ?? []).flatMap((cond) => (
    namedKey(cond, `Trigger "${trigger.id}": guard condition: compared with`)
  ));
  if (trigger.type !== "state_change") return guards;
  const own = { operator: trigger.state_operator ?? ANY_CHANGE, value: trigger.state_value };
  return [...guards, ...namedKey(own, `Trigger "${trigger.id}": compared with on a state change`, "state_trigger")];
}

/** The keys one trigger reads, each with where it is said: the key it
 *  watches (`watched` names it), each guard's key, and each key a guard's or
 *  its own value names. */
export function triggerKeys(trigger: TriggerConfig, watched: string): [string, string][] {
  const found: [string, string][] = trigger.state_key ? [[trigger.state_key, `Trigger "${trigger.id}": ${watched}`]] : [];
  for (const cond of trigger.conditions ?? []) {
    if (cond.key) found.push([cond.key, `Trigger "${trigger.id}": guard condition`]);
  }
  return [...found, ...triggerComparedWith(trigger)];
}

/** A master element as the Used By list names it, and where a click on it goes. */
export function masterLabel(mel: { id: string; label?: string; type: string }): string {
  return `Master Elements → ${mel.label || mel.type} (${mel.id})`;
}

export function masterNav(mel: { id: string }): { view: ViewId; focus: FocusTarget } {
  return { view: "ui-builder", focus: { type: "element", id: mel.id, detail: "master" } };
}

/** A variable a plugin's saved settings read, as the Used By list names it:
 *  the plugin, the place in its settings, and its settings to go to. */
export interface PluginReadVariable {
  varId: string;
  label: string;
  detail: string;
  nav: { view: ViewId; focus: FocusTarget };
}

/** Every variable the plugins' saved settings read (`pluginReferences`): a
 *  setting typed as a state key on `var.<name>`, one per place, plugin by
 *  plugin in the platform's order. */
export function pluginReadVariables(settings: readonly PluginSetting[]): PluginReadVariable[] {
  const found: PluginReadVariable[] = [];
  const placed = new Set<string>();
  for (const setting of settings) {
    if (setting.type !== "state_key" || !setting.value.startsWith("var.")) continue;
    const varId = setting.value.slice(4);
    const place = JSON.stringify([setting.plugin_id, setting.place, varId]);
    if (placed.has(place)) continue;
    placed.add(place);
    found.push({
      varId,
      label: setting.plugin_name,
      detail: setting.place,
      nav: { view: "plugins", focus: { type: "plugin", id: setting.plugin_id } },
    });
  }
  return found;
}

/** A variable a custom page, control or master element is granted, as the
 *  Used By list names it. */
export interface GrantedVariable {
  varId: string;
  label: string;
  detail: string;
  nav?: { view: ViewId; focus: FocusTarget };
}

function granted(holder: { grant?: ElementGrant }): string[] {
  return holder.grant?.variables ?? [];
}

const CONTROL_GRANT = "Granted to this custom control";

/** Every variable a custom page, control or master element is granted, which
 *  it may read and write: pages (each page's own, then its controls), then
 *  master elements. */
export function grantedVariables(project: ProjectConfig): GrantedVariable[] {
  const found: GrantedVariable[] = [];
  for (const page of project.ui.pages) {
    found.push(...granted(page).map((varId) => ({ varId, label: page.name, detail: "Granted to this custom page" })));
    for (const el of page.elements) {
      const label = `${page.name} → ${el.label || el.type} (${el.id})`;
      const nav = { view: "ui-builder" as ViewId, focus: { type: "element", id: el.id, detail: `page:${page.id}` } };
      found.push(...granted(el).map((varId) => ({ varId, label, detail: CONTROL_GRANT, nav })));
    }
  }
  for (const mel of project.ui.master_elements ?? []) {
    found.push(...granted(mel).map((varId) => ({ varId, label: masterLabel(mel), detail: CONTROL_GRANT, nav: masterNav(mel) })));
  }
  return found;
}
