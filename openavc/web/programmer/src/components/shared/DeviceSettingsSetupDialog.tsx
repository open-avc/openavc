import { useState } from "react";
import { syncDeviceFromServer } from "../../store/projectStore";
import type { DriverInfo } from "../../api/types";
import { Modal } from "./Modal";
import { isSecretSetting } from "./secretSetting";
import { QUEUED_FOR_RECONNECT, writeSetting } from "./settingWrite";
import { SettingBox } from "./SettingBox";
import {
  finishAfter,
  initialSetupValues,
  readSetupValues,
  setupResult,
  type SettingResult,
} from "./setupDialogValues";

/** A login is never queued for a device that is not connected: the server
 *  refuses one, so the queue (saved with the project) never holds it. */
const LOGIN_NOT_QUEUED = "Not queued: enter it on the device's page once the device is online.";

type SettingDef = NonNullable<DriverInfo["device_settings"]>[string];

/** One setup setting: its label, the box for its type, its help, and what
 *  writing it did. */
function SetupField({
  settingKey,
  def,
  value,
  onChange,
  result,
}: {
  settingKey: string;
  def: SettingDef | undefined;
  value: string;
  onChange: (text: string) => void;
  result: SettingResult | undefined;
}) {
  const help = String(def?.help ?? "");
  return (
    <div style={{ marginBottom: "var(--space-md)" }}>
      <label
        style={{
          display: "block",
          fontSize: "var(--font-size-sm)",
          color: "var(--text-secondary)",
          marginBottom: "var(--space-xs)",
        }}
      >
        {String(def?.label ?? settingKey)}
      </label>
      <SettingBox
        def={def}
        secret={isSecretSetting(settingKey, def)}
        value={value}
        onChange={onChange}
        style={{ width: "100%" }}
      />
      {help && (
        <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 2 }}>{help}</div>
      )}
      {result && <SetupResultLine result={result} />}
    </div>
  );
}

/** What writing one setting did: saved, queued, a login left for the
 *  device's page, or the error. */
function SetupResultLine({ result }: { result: SettingResult }) {
  const [color, text] = result.success
    ? result.pending ? ["var(--accent)", QUEUED_FOR_RECONNECT] : ["var(--color-success)", "Saved"]
    : result.notQueued ? ["var(--color-warning)", LOGIN_NOT_QUEUED] : ["var(--color-error)", result.error];
  return <div style={{ fontSize: 11, marginTop: 2, color }}>{text}</div>;
}

export function DeviceSettingsSetupDialog({
  deviceId,
  driverInfo,
  onClose,
}: {
  deviceId: string;
  driverInfo: DriverInfo;
  onClose: () => void;
}) {
  const deviceSettings = driverInfo.device_settings ?? {};
  const setupKeys = Object.keys(deviceSettings).filter(
    (k) => deviceSettings[k]?.setup === true
  );

  const [values, setValues] = useState<Record<string, string>>(
    () => initialSetupValues(setupKeys, deviceSettings, deviceId),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [results, setResults] = useState<Record<string, SettingResult>>({});

  if (setupKeys.length === 0) {
    // No setup settings — shouldn't be shown
    return null;
  }

  const handleApply = async () => {
    // Every value is read before any is written to the hardware.
    const read = readSetupValues(setupKeys, deviceSettings, values);
    if (!read.ok) {
      setResults(read.refused);
      setError("Fix the highlighted values before continuing.");
      return;
    }
    const { toWrite } = read;

    setSaving(true);
    setError("");
    const newResults: Record<string, SettingResult> = {};
    // Each is sent to the device, or queued by the server when the device is
    // not connected yet; the server's answer says which.
    for (const key of setupKeys) {
      newResults[key] = setupResult(await writeSetting(deviceId, key, toWrite[key]));
    }

    if (Object.values(newResults).some((r) => r.pending)) {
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

        {setupKeys.map((key) => (
          <SetupField
            key={key}
            settingKey={key}
            def={deviceSettings[key]}
            value={values[key] ?? ""}
            onChange={(text) => setValues((v) => ({ ...v, [key]: text }))}
            result={results[key]}
          />
        ))}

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
