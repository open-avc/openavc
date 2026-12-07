/**
 * What still uses a device, under the question before it is deleted: the
 * project's own parts as they stand on screen, unsaved, and the plugin
 * settings that name it, which only the platform can read
 * (`api/pluginReferences.ts`), both through `findDeviceReferences`.
 *
 * The plugin settings arrive a moment after the question. Until then the
 * list says it is checking them, and when they cannot be had it says so
 * rather than leave them out without a word. Delete is offered throughout:
 * the list only reports.
 */
import { useEffect, useState } from "react";
import { pluginReferences, type PluginSetting } from "../../api/pluginReferences";
import type { ProjectConfig } from "../../api/types";
import { ReferencesWarning } from "../../components/shared/ReferencesWarning";
import { findDeviceReferences } from "./deviceUtils";

const CHECKING = "checking";
const UNKNOWN = "unknown";

/** The plugin settings that name a part of the project, or that the answer
 *  has not come, or that it could not be had. */
type PluginSettings = PluginSetting[] | typeof CHECKING | typeof UNKNOWN;

/** The sentence when the plugin settings could not be checked; the bulk
 *  delete says it too. */
export const PLUGIN_SETTINGS_UNKNOWN = "Could not check plugin settings.";

function usePluginSettings(): PluginSettings {
  const [settings, setSettings] = useState<PluginSettings>(CHECKING);
  useEffect(() => {
    let current = true;
    void pluginReferences().then((answer) => {
      if (current) setSettings(answer ?? UNKNOWN);
    });
    return () => {
      current = false;
    };
  }, []);
  return settings;
}

const NOTE = { marginTop: "var(--space-xs)", fontSize: 12, color: "var(--text-muted)" };

function SettingsNote({ settings }: { settings: PluginSettings }) {
  if (settings === CHECKING) return <div style={NOTE}>Checking plugin settings...</div>;
  if (settings === UNKNOWN) return <div style={NOTE}>{PLUGIN_SETTINGS_UNKNOWN}</div>;
  return null;
}

export function DeviceUses({ project, deviceId }: { project: ProjectConfig; deviceId: string }) {
  const settings = usePluginSettings();
  const refs = findDeviceReferences(project, deviceId, Array.isArray(settings) ? settings : []);
  return (
    <>
      <ReferencesWarning subject="device" refs={refs} />
      <SettingsNote settings={settings} />
    </>
  );
}
