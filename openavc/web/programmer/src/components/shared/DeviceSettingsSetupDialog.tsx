import { useState } from "react";
import * as api from "../../api/restClient";
import { ApiError, parseApiError } from "../../api/errors";
import { syncDeviceFromServer } from "../../store/projectStore";
import type { DriverInfo } from "../../api/types";
import { validateSettingValue } from "../driver-builder/deviceSettingsHelpers";
import { Modal } from "./Modal";
import { normalizeOptionList } from "./paramOptions";
import { BooleanOptions } from "./BooleanOptions";
import { isSecretSetting } from "./secretSetting";
import { settingStartText } from "./settingValue";

/** A login is never queued for a device that is not connected: the server
 *  refuses one, so the queue (saved with the project) never holds it. */
const LOGIN_NOT_QUEUED = "Not queued: enter it on the device's page once the device is online.";

type SettingResult = { success: boolean; error?: string; pending?: boolean; notQueued?: boolean };

/** What a live write that failed leaves for one setting: queued for a device
 *  that is not connected (503), a login excepted, else the error. */
function failedWriteResult(e: unknown, key: string, def: unknown): SettingResult {
  if (!(e instanceof ApiError && e.status === 503)) return { success: false, error: parseApiError(e) };
  return isSecretSetting(key, def) ? { success: false, notQueued: true } : { success: true, pending: true };
}

/** How the dialog ends once every setting has a result: a banner for a
 *  failure, open while a login waits to be entered on the device's page, a
 *  short pause to show what was queued, else closed at once. */
function finishAfter(results: Record<string, SettingResult>): "failed" | "stay" | "linger" | "close" {
  const all = Object.values(results);
  if (all.some((r) => !r.success && !r.pending && !r.notQueued)) return "failed";
  if (all.some((r) => r.notQueued)) return "stay";
  return all.some((r) => r.pending) ? "linger" : "close";
}

/** Generate a non-clashing default value for a unique device setting. */
function generateUniqueDefault(
  baseDefault: string,
  _key: string,
  _existingDeviceIds: string[],
  deviceId: string,
): string {
  // For unique settings like NDI names, append the device ID suffix
  // to avoid clashes when multiple devices of the same type are added.
  if (!baseDefault) return deviceId;
  return `${baseDefault}-${deviceId}`;
}

export function DeviceSettingsSetupDialog({
  deviceId,
  driverInfo,
  existingDeviceIds,
  onClose,
}: {
  deviceId: string;
  driverInfo: DriverInfo;
  existingDeviceIds: string[];
  onClose: () => void;
}) {
  const deviceSettings = driverInfo.device_settings ?? {};
  const setupKeys = Object.keys(deviceSettings).filter(
    (k) => deviceSettings[k]?.setup === true
  );

  const [values, setValues] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const key of setupKeys) {
      const def = deviceSettings[key];
      // Never pre-fill a password/secret setting — it must start blank.
      if (isSecretSetting(key, def)) {
        initial[key] = "";
        continue;
      }
      // A list starts on the option it shows, so that is what is written.
      let defaultVal = settingStartText(def, def?.default);

      // Generate unique value if needed
      if (def?.unique) {
        defaultVal = generateUniqueDefault(defaultVal, key, existingDeviceIds, deviceId);
      }

      initial[key] = defaultVal;
    }
    return initial;
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [results, setResults] = useState<Record<string, SettingResult>>({});

  if (setupKeys.length === 0) {
    // No setup settings — shouldn't be shown
    return null;
  }

  const handleApply = async () => {
    // Enforce the driver-declared min/max (numeric) and regex (string)
    // constraints before pushing anything to hardware.
    const validationResults: Record<string, { success: boolean; error?: string }> = {};
    let anyInvalid = false;
    for (const key of setupKeys) {
      const check = validateSettingValue(values[key] ?? "", deviceSettings[key]);
      if (!check.ok) {
        validationResults[key] = { success: false, error: check.error };
        anyInvalid = true;
      }
    }
    if (anyInvalid) {
      setResults(validationResults);
      setError("Fix the highlighted values before continuing.");
      return;
    }

    setSaving(true);
    setError("");
    const newResults: Record<string, SettingResult> = {};

    // Coerce all values first
    const coercedValues: Record<string, unknown> = {};
    for (const key of setupKeys) {
      const def = deviceSettings[key];
      const fieldType = String(def?.type ?? "string");
      let coerced: unknown = values[key];
      if (fieldType === "integer") coerced = parseInt(values[key], 10) || 0;
      else if (fieldType === "number") coerced = parseFloat(values[key]) || 0;
      else if (fieldType === "boolean") coerced = values[key] === "true";
      coercedValues[key] = coerced;
    }

    // Try to push each setting immediately
    const failedSettings: Record<string, unknown> = {};
    for (const key of setupKeys) {
      try {
        await api.setDeviceSetting(deviceId, key, coercedValues[key]);
        newResults[key] = { success: true };
      } catch (e) {
        // 503 = "device not connected": stash the value to push once it's back
        // online (see storePendingSettings below), rather than reporting a fail.
        newResults[key] = failedWriteResult(e, key, deviceSettings[key]);
        if (newResults[key].pending) failedSettings[key] = coercedValues[key];
      }
    }

    // Store any connection-failed settings as pending
    if (Object.keys(failedSettings).length > 0) {
      try {
        await api.storePendingSettings(deviceId, failedSettings);
      } catch (e) {
        // Surface the per-field results before bailing — some keys may have
        // applied online, so the dialog should still show their Saved/Queued
        // state instead of only the generic queue-failure banner.
        setResults(newResults);
        setError(`Failed to queue settings: ${parseApiError(e)}`);
        setSaving(false);
        return;
      }
      // The server owns the queue and the device page reads it from there.
      // Queuing saved the project, so bring a clean tab to the new revision
      // or its next save is refused as another session's; a tab with unsaved
      // edits keeps them, and no copy of the queue goes into it.
      await syncDeviceFromServer(deviceId);
    }

    setResults(newResults);
    const finish = finishAfter(newResults);
    setError(finish === "failed" ? "Some settings failed to save. You can retry or skip." : "");
    // All settings either applied or queued: close with a brief delay so the
    // user sees the message.
    if (finish === "linger") setTimeout(onClose, 1500);
    else if (finish === "close") onClose();
    setSaving(false);
  };

  return (
    <Modal
      onClose={onClose}
      label="Device Setup"
      panelStyle={{
        padding: "var(--space-xl)",
        width: 480,
        maxHeight: "80vh",
        overflow: "auto",
      }}
    >
        <h3 style={{ fontSize: "var(--font-size-lg)", marginBottom: "var(--space-sm)" }}>
          Device Setup
        </h3>
        <p style={{ fontSize: "var(--font-size-sm)", color: "var(--text-muted)", marginBottom: "var(--space-lg)" }}>
          Configure initial device settings. These will be pushed to the device.
        </p>

        {error && (
          <div
            style={{
              background: "rgba(244,67,54,0.15)",
              color: "var(--color-error)",
              padding: "var(--space-sm) var(--space-md)",
              borderRadius: "var(--border-radius)",
              marginBottom: "var(--space-md)",
              fontSize: "var(--font-size-sm)",
            }}
          >
            {error}
          </div>
        )}

        {setupKeys.map((key) => {
          const def = deviceSettings[key];
          const label = String(def?.label ?? key);
          const help = String(def?.help ?? "");
          const fieldType = String(def?.type ?? "string");
          const enumValues = def?.values as unknown[] | undefined;
          const enumOptions = normalizeOptionList(enumValues ?? []);
          const result = results[key];

          return (
            <div key={key} style={{ marginBottom: "var(--space-md)" }}>
              <label
                style={{
                  display: "block",
                  fontSize: "var(--font-size-sm)",
                  color: "var(--text-secondary)",
                  marginBottom: "var(--space-xs)",
                }}
              >
                {label}
              </label>
              {fieldType === "boolean" ? (
                <select
                  value={values[key] ?? ""}
                  onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))}
                  style={{ width: "100%" }}
                >
                  <BooleanOptions />
                </select>
              ) : fieldType === "enum" && enumValues ? (
                <select
                  value={values[key] ?? ""}
                  onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))}
                  style={{ width: "100%" }}
                >
                  {enumOptions.map((o) => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
              ) : (
                <input
                  value={values[key] ?? ""}
                  onChange={(e) => setValues((v) => ({ ...v, [key]: e.target.value }))}
                  type={
                    isSecretSetting(key, def)
                      ? "password"
                      : fieldType === "integer" || fieldType === "number"
                        ? "number"
                        : "text"
                  }
                  min={
                    (fieldType === "integer" || fieldType === "number") && def?.min !== undefined
                      ? def.min
                      : undefined
                  }
                  max={
                    (fieldType === "integer" || fieldType === "number") && def?.max !== undefined
                      ? def.max
                      : undefined
                  }
                  pattern={fieldType === "string" && def?.regex ? def.regex : undefined}
                  autoComplete="new-password"
                  style={{ width: "100%" }}
                />
              )}
              {help && (
                <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 2 }}>{help}</div>
              )}
              {result && (
                <div
                  style={{
                    fontSize: 11,
                    marginTop: 2,
                    color: result.success
                      ? (result.pending ? "var(--accent)" : "var(--color-success)")
                      : result.notQueued ? "var(--color-warning)" : "var(--color-error)",
                  }}
                >
                  {result.success
                    ? result.pending
                      ? "Queued: will be applied when device connects"
                      : "Saved"
                    : result.notQueued ? LOGIN_NOT_QUEUED : result.error}
                </div>
              )}
            </div>
          );
        })}

        <div
          style={{
            display: "flex",
            justifyContent: "flex-end",
            gap: "var(--space-sm)",
            marginTop: "var(--space-lg)",
          }}
        >
          <button
            onClick={onClose}
            style={{
              padding: "var(--space-sm) var(--space-lg)",
              borderRadius: "var(--border-radius)",
              background: "var(--bg-hover)",
            }}
          >
            Skip
          </button>
          <button
            onClick={handleApply}
            disabled={saving}
            style={{
              padding: "var(--space-sm) var(--space-lg)",
              borderRadius: "var(--border-radius)",
              background: "var(--accent-bg)",
              color: "var(--text-on-accent)",
              opacity: saving ? 0.6 : 1,
            }}
          >
            {saving ? "Applying..." : "Apply Settings"}
          </button>
        </div>
    </Modal>
  );
}

/** Check if a driver has any setup settings. */
export function hasDriverSetupSettings(driverInfo: DriverInfo | undefined): boolean {
  if (!driverInfo?.device_settings) return false;
  return Object.values(driverInfo.device_settings).some((s) => s.setup === true);
}
