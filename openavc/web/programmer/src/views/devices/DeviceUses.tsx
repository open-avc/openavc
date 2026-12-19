/**
 * What still uses a device, under the question before it is deleted: the
 * project's own parts as they stand on screen, unsaved, and the plugin
 * settings that name it, which only the platform can read
 * (`components/shared/pluginSettings.tsx`), both through
 * `findDeviceReferences`. Delete is offered throughout: the list only reports.
 */
import type { ProjectConfig } from "../../api/types";
import { ReferencesWarning } from "../../components/shared/ReferencesWarning";
import { knownSettings, PluginSettingsNote, usePluginSettings } from "../../components/shared/pluginSettings";
import { findDeviceReferences } from "./deviceUtils";

export function DeviceUses({ project, deviceId }: { project: ProjectConfig; deviceId: string }) {
  const settings = usePluginSettings();
  const refs = findDeviceReferences(project, deviceId, knownSettings(settings));
  return (
    <>
      <ReferencesWarning subject="device" refs={refs} />
      <PluginSettingsNote settings={settings} />
    </>
  );
}
