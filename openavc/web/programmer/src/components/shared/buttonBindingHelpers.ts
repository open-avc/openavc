// Pure helpers behind the shared button binding editor
// (ButtonBindingEditor.tsx — web UI Builder and Surface Configurator).
//
// A button's `press` binding is an array of action objects. The runtimes
// (panel/engine and control surfaces) fire EVERY entry in order in tap
// mode, and the mode/toggle/hold config always rides on press[0] next to
// its action fields. These helpers keep that shape intact through edits:
// splitting press[0] into config vs. action, and rebuilding the array when
// the primary action is set or removed — removing the primary promotes the
// next action instead of discarding the rest of the list.

/** The config keys that live on press[0] alongside the action fields: the
 *  press's mode and what the mode needs. They are the control's, not that
 *  action's, so an edit that takes press[0] away hands them to the action that
 *  is first next (here, and a page delete in projectRewrites.ts). Mirrors
 *  `PRESS_SETTING_FIELDS` in openavc/ui/press_settings.py. */
export const PRESS_CONFIG_KEYS = [
  "mode",
  "off_action",
  "hold_action",
  "hold_repeat_ms",
  "hold_threshold_ms",
  "toggle_key",
  "toggle_value",
  "on_label",
  "off_label",
] as const;

/** A press mode's own action, by its field: what a press in that mode runs
 *  besides the press list. Mirrors `MODE_ACTION_FIELDS` in
 *  openavc/ui/press_settings.py. */
const MODE_ACTION_FIELDS: Record<string, string> = { toggle: "off_action", tap_hold: "hold_action" };

/** `value` as an object with fields, or null: no array, no null. */
function asFields(value: unknown): Record<string, unknown> | null {
  const isObject = typeof value === "object" && value !== null && !Array.isArray(value);
  return isObject ? (value as Record<string, unknown>) : null;
}

/** A string that is not blank. */
function isText(value: unknown): boolean {
  return typeof value === "string" && value !== "";
}

/** No action named: absent, null or blank. */
function namesNoAction(entry: Record<string, unknown>): boolean {
  return entry.action === undefined || entry.action === null || entry.action === "";
}

/** The action `entry`'s mode runs besides the press list, as written;
 *  undefined when its mode runs none. A toggle with no key to watch presses
 *  as a tap, so its `off_action` never runs. */
function modeAction(entry: Record<string, unknown>): unknown {
  const mode = entry.mode;
  if (typeof mode !== "string" || !Object.prototype.hasOwnProperty.call(MODE_ACTION_FIELDS, mode)) return undefined;
  if (mode === "toggle" && !isText(entry.toggle_key)) return undefined;
  return entry[MODE_ACTION_FIELDS[mode]];
}

/**
 * Whether `entry`, the first of a press list, holds the press's settings and
 * no action of its own, and is whole that way: it names no action, and its
 * mode runs the action it holds, a toggle with a key to watch its
 * `off_action`, a tap-and-hold its `hold_action`. A tap then runs whatever
 * follows it in the list. It is what a button keeps when its only tap action
 * is removed (`pressAfterActionEdit`) or goes with a deleted page
 * (projectRewrites.ts), and the action review does not read it as an action.
 * Mirrors `press_settings_alone` in openavc/ui/press_settings.py.
 */
export function pressSettingsAlone(entry: unknown): boolean {
  const first = asFields(entry);
  if (first === null || !namesNoAction(first)) return false;
  const held = asFields(modeAction(first));
  return held !== null && Object.keys(held).length > 0;
}

/** Whether a `do.<interaction>` list opens with the press's settings alone.
 *  Only a press list can. Mirrors `settings_first` in
 *  openavc/ui/press_settings.py. */
export function settingsFirst(interaction: string, entries: readonly unknown[]): boolean {
  return interaction === "press" && entries.length > 0 && pressSettingsAlone(entries[0]);
}

/**
 * `action` without the fields a press's first action carries for the press.
 * One written on a later action is never read there, so an action that
 * becomes first sheds its own before it is handed the press's. Mirrors
 * `without_press_settings` in openavc/ui/press_settings.py.
 */
export function withoutPressConfig(action: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(action).filter(([key]) => !(PRESS_CONFIG_KEYS as readonly string[]).includes(key)),
  );
}

/**
 * The mode/toggle/hold config carried by press[0], without its action
 * fields. Empty-ish values are dropped (toggle_value keeps false — "on
 * when false" is a valid toggle).
 */
export function pressConfigFields(
  press: Record<string, unknown>,
): Record<string, unknown> {
  const config: Record<string, unknown> = {};
  for (const key of PRESS_CONFIG_KEYS) {
    if (key === "toggle_value") {
      if (press.toggle_value !== undefined) config.toggle_value = press.toggle_value;
    } else if (press[key]) {
      config[key] = press[key];
    }
  }
  return config;
}

/**
 * The action fields of press[0], without its mode/toggle/hold config.
 * Null when no action is configured (a config-only entry is valid: a
 * toggle can carry just its Off Action, which fires via toggle_off).
 */
export function pressActionFields(
  press: Record<string, unknown>,
): Record<string, unknown> | null {
  const action: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(press)) {
    if (!(PRESS_CONFIG_KEYS as readonly string[]).includes(key)) {
      action[key] = value;
    }
  }
  return Object.keys(action).length > 0 ? action : null;
}

/**
 * Rebuilds the press array after the primary action is edited (`value`)
 * or removed (`value === null`), preserving the press[0] config and the
 * additional actions. On remove, the first additional action is promoted
 * to primary — the runtimes fire the whole list, so dropping the extras
 * (or leaving them behind an action-less primary in a non-tap mode, where
 * the editor can't show them) silently changes what the button does. The
 * promoted action sheds any press config it carried itself, which was never
 * read while it was not first, so the button presses as it did.
 * Returns null only when nothing remains to keep.
 */
export function pressAfterActionEdit(
  press: Record<string, unknown>,
  extraActions: readonly Record<string, unknown>[],
  value: Record<string, unknown> | null,
): Record<string, unknown>[] | null {
  const config = pressConfigFields(press);
  if (value) {
    return [{ ...config, ...value }, ...extraActions];
  }
  if (extraActions.length > 0) {
    const [promoted, ...rest] = extraActions;
    return [{ ...config, ...withoutPressConfig(promoted) }, ...rest];
  }
  return Object.keys(config).length > 0 ? [config] : null;
}
