/**
 * What each plugin's saved settings name in the project: a macro, a device, a
 * command or a state key, each in the place a person finds it.
 *
 * Served by `GET /api/devices/plugin-references` (`core/plugin_config.py`
 * `project_config_references`): only the platform can read a plugin's own
 * layout (a control surface's keys), and a plugin's settings are saved as
 * they are edited, so the saved ones are the ones on screen. The device
 * delete reads it (`findDeviceReferences` in `views/devices/deviceUtils.ts`).
 */
import { request } from "./base";

/** One part a plugin's settings name. `field` is its path in the saved config,
 *  for a setting the plugin's schema types; a place the plugin named itself
 *  has none. */
export interface PluginSetting {
  plugin_id: string;
  plugin_name: string;
  type: string;
  value: string;
  place: string;
  field?: string;
}

function isSetting(entry: unknown): entry is PluginSetting {
  if (!entry || typeof entry !== "object") return false;
  const s = entry as Record<string, unknown>;
  return ["plugin_id", "plugin_name", "type", "value", "place"].every((k) => typeof s[k] === "string");
}

/**
 * Every plugin setting that names a part of the project, in the platform's
 * order. Never throws and never rejects: a failed request answers
 * `undefined`, "not known", which is not the same as "nothing names it".
 */
export async function pluginReferences(): Promise<PluginSetting[] | undefined> {
  try {
    const reply = await request<{ references?: unknown }>("/devices/plugin-references");
    const refs = reply?.references;
    if (!Array.isArray(refs) || !refs.every(isSetting)) return undefined;
    return refs;
  } catch {
    return undefined;
  }
}
