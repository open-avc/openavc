import type { PluginSetting } from "../../api/pluginReferences";
import type { ElementGrant, MacroStep, ProjectConfig, UIElement } from "../../api/types";
import { referencedKey } from "../../api/conditionEval";
import { namedRows } from "../../components/ui-builder/liveName";
import { resolveMatrixAxis } from "../../components/ui-builder/matrixModel";

/**
 * True when `value` is a state key that targets device `deviceId` — i.e. it is
 * exactly `device.<deviceId>` or begins `device.<deviceId>.`. Anchored on both
 * ends so `device.proj1` never matches a sibling `device.proj10` (a substring
 * or bare `startsWith` would over-report). A leading `$` — a dynamic macro
 * param/value reference like `$device.<id>.volume` — is tolerated.
 */
function keyTargetsDevice(value: unknown, deviceId: string): boolean {
  if (typeof value !== "string") return false;
  const s = value.startsWith("$") ? value.slice(1) : value;
  const prefix = `device.${deviceId}`;
  return s === prefix || s.startsWith(`${prefix}.`);
}

/** True when a condition's value names a key of this device
 *  (`$device.<id>.input`, `referencedKey`): the condition compares with that
 *  key's value. A value written as text names nothing. */
function valueNamesDevice(value: unknown, deviceId: string): boolean {
  return keyTargetsDevice(referencedKey(value), deviceId);
}

/** True when a step's condition reads this device: its key, or a key its value names. */
function conditionReadsDevice(condition: { key?: unknown; value?: unknown } | undefined, deviceId: string): boolean {
  if (!condition) return false;
  return keyTargetsDevice(condition.key, deviceId) || valueNamesDevice(condition.value, deviceId);
}

/**
 * True when a device group `groupId` exists and lists `deviceId` as a member —
 * used to resolve a `group.command` step/action back to the devices it drives.
 */
function groupContainsDevice(project: ProjectConfig, groupId: unknown, deviceId: string): boolean {
  if (typeof groupId !== "string") return false;
  const group = (project.device_groups ?? []).find((g) => g.id === groupId);
  return !!group?.device_ids?.includes(deviceId);
}

/**
 * Recursively test whether any string in a value tree references the device
 * as a state key, or whether any object node is a command action/step that
 * targets the device directly (`device: "<id>"`) or via a `group.command`
 * whose group contains it. Covers macro-step params, `state.set` values, and
 * the show/do binding trees on UI elements — all of which nest device
 * references at arbitrary depth.
 */
function treeReferencesDevice(value: unknown, deviceId: string, project: ProjectConfig): boolean {
  if (typeof value === "string") return keyTargetsDevice(value, deviceId);
  if (Array.isArray(value)) return value.some((v) => treeReferencesDevice(v, deviceId, project));
  if (value && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    if (obj.device === deviceId) return true;
    if (groupContainsDevice(project, obj.group, deviceId)) return true;
    return Object.values(obj).some((v) => treeReferencesDevice(v, deviceId, project));
  }
  return false;
}

/**
 * True when a single macro step targets the device: a direct `device.command`,
 * a `group.command` on a group containing it, a `state.set`/guard key, or a
 * `$device.<id>` reference buried in params or the set value. Does NOT descend
 * into `then_steps`/`else_steps` — the caller walks those so each nested step
 * is counted on its own.
 */
function stepTargetsDevice(step: MacroStep, deviceId: string, project: ProjectConfig): boolean {
  if (step.device === deviceId) return true;
  if (groupContainsDevice(project, step.group, deviceId)) return true;
  if (keyTargetsDevice(step.key, deviceId)) return true;
  if (conditionReadsDevice(step.condition, deviceId)) return true;
  if (conditionReadsDevice(step.skip_if, deviceId)) return true;
  if (treeReferencesDevice(step.params, deviceId, project)) return true;
  if (treeReferencesDevice(step.value, deviceId, project)) return true;
  return false;
}

/** Count steps referencing the device, recursing into conditional branches. */
function countStepReferences(steps: MacroStep[], deviceId: string, project: ProjectConfig): number {
  let count = 0;
  for (const step of steps) {
    if (stepTargetsDevice(step, deviceId, project)) count++;
    if (step.then_steps) count += countStepReferences(step.then_steps, deviceId, project);
    if (step.else_steps) count += countStepReferences(step.else_steps, deviceId, project);
  }
  return count;
}

/**
 * True when an event trigger pattern targets the device. Device lifecycle
 * events are `device.<event>.<deviceId>` (connected, disconnected, error, …),
 * so match the id only as a whole dotted segment (never `proj10` for `proj1`),
 * and ignore wildcard globs that fan out to every device.
 */
function eventPatternTargetsDevice(pattern: unknown, deviceId: string): boolean {
  if (typeof pattern !== "string" || !pattern.startsWith("device.")) return false;
  return pattern.split(".").includes(deviceId);
}

/** What an element writes that can name a device: its bindings, the live
 *  names of its own rows (`namedRows`), and a matrix's row routes. The panel runs a row's route instead of the element's
 *  `do.route` for that row, so it is a `do` binding kept in `matrix_config`:
 *  every row's is read, as written. Mirrors `_row_routes_reference_device` in
 *  core/device_references.py. */
function namingParts(el: UIElement): unknown[] {
  const named = [el.bindings, ...namedRows(el).map(([, key]) => key)];
  if (el.type !== "matrix") return named;
  const config = (el as unknown as Record<string, unknown>).matrix_config;
  const routes = resolveMatrixAxis(config, "destinations").filter((row) => Array.isArray(row.route));
  return [...named, ...routes.map((row) => row.route)];
}

/** The devices a control's or a page's grant lets it read and command. A
 *  grant names devices by id, not by state key. Mirrors `_grant_names_device`
 *  in core/device_references.py. */
function grantedDevices(holder: { grant?: ElementGrant }): string[] {
  const devices = holder.grant?.devices;
  return Array.isArray(devices) ? devices : [];
}

/** What the UI still names the device by: each page (a page handed over to
 *  markup by its own grant, then its elements), then the master elements,
 *  which carry their own bindings and are repeated across pages. An element
 *  names it by its bindings, a matrix's row routes, or its grant. */
function uiReferences(project: ProjectConfig, deviceId: string): string[] {
  const refs: string[] = [];
  const names = (el: UIElement) =>
    grantedDevices(el).includes(deviceId) || treeReferencesDevice(namingParts(el), deviceId, project);
  for (const page of project.ui?.pages ?? []) {
    if (grantedDevices(page).includes(deviceId)) refs.push(`UI page "${page.name}"`);
    const named = page.elements.filter(names);
    refs.push(...named.map((el) => `UI page "${page.name}" element "${el.label || el.id}"`));
  }
  const masters = (project.ui?.master_elements ?? []).filter(names);
  refs.push(...masters.map((master) => `UI master element "${master.label || master.id}"`));
  return refs;
}

/** A plugin setting as the walk reads a binding (`treeReferencesDevice`): a
 *  device setting as an action naming that device, a state key as the key.
 *  Any other type names no device; a command is named beside its device,
 *  which is the reference. Mirrors `_setting_as_binding` in
 *  core/device_references.py. */
function settingAsBinding(setting: PluginSetting): unknown {
  if (setting.type === "device_ref") return { device: setting.value };
  return setting.type === "state_key" ? setting.value : null;
}

/** Each plugin setting `names` accepts, one per place, as the platform words
 *  it: `Plugin "<name>": <place>`. */
function pluginReferences(settings: readonly PluginSetting[], names: (setting: PluginSetting) => boolean): string[] {
  const places = new Map(settings.filter(names).map((setting) => [JSON.stringify([setting.plugin_id, setting.place]), setting]));
  return [...places.values()].map((setting) => `Plugin "${setting.plugin_name}": ${setting.place}`);
}

/** What still names the device, as sentences in the platform's order. The
 *  project is the one on screen, unsaved; `pluginSettings` is what the
 *  plugins' saved settings name (`api/pluginReferences.ts`), which only the
 *  platform can read. */
export function findDeviceReferences(
  project: ProjectConfig,
  deviceId: string,
  pluginSettings: readonly PluginSetting[],
): string[] {
  const refs: string[] = [];

  // Device group membership — a group.command acts on this device, and a
  // dangling id left behind after delete is itself a broken reference.
  for (const group of project.device_groups ?? []) {
    if (group.device_ids?.includes(deviceId)) {
      refs.push(`Device group "${group.name}"`);
    }
  }

  // Macro steps (recursing into conditional branches) + triggers.
  for (const macro of project.macros) {
    const stepHits = countStepReferences(macro.steps, deviceId, project);
    if (stepHits > 0) {
      refs.push(`Macro "${macro.name}": ${stepHits} step(s)`);
    }
    for (const t of macro.triggers ?? []) {
      if (keyTargetsDevice(t.state_key, deviceId)) {
        refs.push(`Macro "${macro.name}" trigger: ${t.state_key}`);
      }
      if (eventPatternTargetsDevice(t.event_pattern, deviceId)) {
        refs.push(`Macro "${macro.name}" trigger: ${t.event_pattern}`);
      }
      if (t.type === "state_change" && valueNamesDevice(t.state_value, deviceId)) {
        refs.push(`Macro "${macro.name}" trigger: ${t.state_value}`);
      }
      for (const c of t.conditions ?? []) {
        if (keyTargetsDevice(c.key, deviceId)) {
          refs.push(`Macro "${macro.name}" trigger condition: ${c.key}`);
        } else if (valueNamesDevice(c.value, deviceId)) {
          refs.push(`Macro "${macro.name}" trigger condition: ${c.value}`);
        }
      }
    }
  }

  refs.push(...uiReferences(project, deviceId));
  refs.push(...pluginReferences(pluginSettings, (setting) => treeReferencesDevice(settingAsBinding(setting), deviceId, project)));
  return refs;
}
