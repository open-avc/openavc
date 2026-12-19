/**
 * The plugins' saved settings as a delete's question reads them
 * (`api/pluginReferences.ts`), which only the platform can read: asked when
 * the question opens, arriving a moment after it. Until then the question
 * says it is checking them, and when they cannot be had it says so rather
 * than leave them out without a word. The device delete (`DeviceUses`) and a
 * variable's delete (`VariableUses`) ask them this way.
 */
import { useEffect, useState } from "react";
import { pluginReferences, type PluginSetting } from "../../api/pluginReferences";

const CHECKING = "checking";
const UNKNOWN = "unknown";

/** The plugin settings that name a part of the project, or that the answer
 *  has not come, or that it could not be had. */
export type PluginSettings = PluginSetting[] | typeof CHECKING | typeof UNKNOWN;

/** The sentence when the plugin settings could not be checked; the device
 *  list's bulk delete says it too. */
export const PLUGIN_SETTINGS_UNKNOWN = "Could not check plugin settings.";

/** The plugin settings, asked once when the caller first draws, and again
 *  whenever `askAgainOn` changes. */
export function usePluginSettings(askAgainOn?: unknown): PluginSettings {
  const [settings, setSettings] = useState<PluginSettings>(CHECKING);
  useEffect(() => {
    let current = true;
    void pluginReferences().then((answer) => {
      if (current) setSettings(answer ?? UNKNOWN);
    });
    return () => {
      current = false;
    };
  }, [askAgainOn]);
  return settings;
}

/** The settings known so far: none while checking or when they could not be had. */
export function knownSettings(settings: PluginSettings): PluginSetting[] {
  return Array.isArray(settings) ? settings : [];
}

const NOTE = { marginTop: "var(--space-xs)", fontSize: 12, color: "var(--text-muted)" };

/** The line under a delete's question while the settings are checked, or
 *  when they could not be; nothing once they are known. */
export function PluginSettingsNote({ settings }: { settings: PluginSettings }) {
  if (settings === CHECKING) return <div style={NOTE}>Checking plugin settings...</div>;
  if (settings === UNKNOWN) return <div style={NOTE}>{PLUGIN_SETTINGS_UNKNOWN}</div>;
  return null;
}
