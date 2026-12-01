/**
 * The Device Setup dialog's values (DeviceSettingsSetupDialog.tsx): what each
 * setup setting's box starts with, each value read the way the server reads
 * it before any is written, what the setting door did with each, and how the
 * dialog ends once every setting has a result.
 */
import type { DriverInfo } from "../../api/types";
import { isSecretSetting } from "./secretSetting";
import { readSettingValue, settingStartText } from "./settingValue";
import type { SettingWriteResult } from "./settingWrite";

export type SettingResult = { success: boolean; error?: string; pending?: boolean; notQueued?: boolean };

/** What the setting door did with one setting, as the dialog shows it:
 *  saved, queued for a device not connected, a login it would not queue,
 *  else the error. */
export function setupResult(written: SettingWriteResult): SettingResult {
  if (written.outcome === "failed") return { success: false, error: written.error };
  if (written.outcome === "login_not_queued") return { success: false, notQueued: true };
  return written.outcome === "queued" ? { success: true, pending: true } : { success: true };
}

/** How the dialog ends once every setting has a result: a banner for a
 *  failure, open while a login waits to be entered on the device's page, a
 *  short pause to show what was queued, else closed at once. */
export function finishAfter(results: Record<string, SettingResult>): "failed" | "stay" | "linger" | "close" {
  const all = Object.values(results);
  if (all.some((r) => !r.success && !r.pending && !r.notQueued)) return "failed";
  if (all.some((r) => r.notQueued)) return "stay";
  return all.some((r) => r.pending) ? "linger" : "close";
}

/** Each setup setting's value as the server reads it (readSettingValue), or,
 *  when any is refused, what to enter instead for each one refused. */
export function readSetupValues(
  setupKeys: string[],
  deviceSettings: NonNullable<DriverInfo["device_settings"]>,
  values: Record<string, string>,
): { ok: true; toWrite: Record<string, unknown> } | { ok: false; refused: Record<string, SettingResult> } {
  const toWrite: Record<string, unknown> = {};
  const refused: Record<string, SettingResult> = {};
  for (const key of setupKeys) {
    const reading = readSettingValue(deviceSettings[key], values[key] ?? "");
    if (reading.ok) toWrite[key] = reading.value;
    else refused[key] = { success: false, error: reading.error };
  }
  return Object.keys(refused).length > 0 ? { ok: false, refused } : { ok: true, toWrite };
}

/** Generate a non-clashing default value for a unique device setting. */
export function generateUniqueDefault(baseDefault: string, deviceId: string): string {
  // For unique settings like NDI names, append the device ID suffix
  // to avoid clashes when multiple devices of the same type are added.
  if (!baseDefault) return deviceId;
  return `${baseDefault}-${deviceId}`;
}

/** What each setup setting's box starts with: blank for a login (never
 *  pre-filled), else its default as its box shows it (a list starts on the
 *  option it shows, so that is what is written), made unique per device
 *  where the setting must be. */
export function initialSetupValues(
  setupKeys: string[],
  deviceSettings: NonNullable<DriverInfo["device_settings"]>,
  deviceId: string,
): Record<string, string> {
  const initial: Record<string, string> = {};
  for (const key of setupKeys) {
    const def = deviceSettings[key];
    if (isSecretSetting(key, def)) {
      initial[key] = "";
      continue;
    }
    const start = settingStartText(def, def?.default);
    initial[key] = def?.unique ? generateUniqueDefault(start, deviceId) : start;
  }
  return initial;
}

