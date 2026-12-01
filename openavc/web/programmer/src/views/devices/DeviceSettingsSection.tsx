/**
 * Device Settings on a device's page: the settings the driver can read and
 * write on the device itself (an input name, a volume, a network option), each
 * changed in place.
 *
 * A value is read the way the server reads it before it is sent
 * (readSettingValue, which the Device Setup dialog asks too): a blank or
 * mistyped number is refused rather than written to the hardware as 0, and a
 * Yes / No or a choice starts on the option its list shows. A setting is
 * edited whether or not the device is connected: the server's setting door
 * (settingWrite.ts) sends it, or queues it for the next connection when the
 * device is away and says "Queued: sent when the device reconnects", and the
 * tab is brought to the project the queue was saved in. A value queued for
 * the device that has not landed is marked pending, as the server's queue
 * holds it; the server sends it again on the next connection. The list and the
 * queue are read again every five seconds and a second after a save, and the
 * value shown is the live one when the device reports it. A setting the driver
 * marks secret (a login) reads masked and is edited in a password box; it is
 * never queued, so it waits for the device to be connected.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Loader2, Pencil, Settings, X } from "lucide-react";
import * as api from "../../api/restClient";
import type { DeviceSettingValue } from "../../api/types";
import { BooleanOptions } from "../../components/shared/BooleanOptions";
import { normalizeOptionList, settingValueText } from "../../components/shared/paramOptions";
import { isSecretSetting } from "../../components/shared/secretSetting";
import { readSettingValue, settingStartText } from "../../components/shared/settingValue";
import { QUEUED_FOR_RECONNECT, writeSetting } from "../../components/shared/settingWrite";
import { isNumericType } from "../../components/shared/valueTypeTraits";
import { useConnectionStore } from "../../store/connectionStore";
import { syncDeviceFromServer } from "../../store/projectStore";
import { sectionTitleStyle, surfaceStyle } from "./deviceSectionStyles";

type SaveResult = { key: string; success: boolean; queued?: boolean; error?: string };

/** What a login's edit button says while the device is away. */
const LOGIN_WAITS = "Device must be connected to enter a login";

const NOTHING_QUEUED: Record<string, unknown> = {};

/** How a secret setting's value reads: masked, whatever it is. */
const MASKED_VALUE = "••••••••";

/** The device's settings and its queue as the server last read them, polled
 *  while shown. `reloadSoon` reads them again a second after a save. */
function useDeviceSettings(deviceId: string) {
  const [settings, setSettings] = useState<Record<string, DeviceSettingValue>>({});
  const [pending, setPending] = useState<Record<string, unknown>>(NOTHING_QUEUED);
  const [loaded, setLoaded] = useState(false);
  const mounted = useRef(false);
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadSettings = useCallback(() => {
    if (!mounted.current) return;
    api.getDeviceSettings(deviceId).then((data) => {
      if (!mounted.current) return;
      setSettings(data.settings);
      setPending(data.pending ?? NOTHING_QUEUED);
      setLoaded(true);
    }).catch(() => { if (mounted.current) setLoaded(true); });
  }, [deviceId]);

  useEffect(() => {
    mounted.current = true;
    loadSettings();
    const interval = setInterval(loadSettings, 5000);
    return () => {
      mounted.current = false;
      clearInterval(interval);
      if (refreshTimer.current !== null) clearTimeout(refreshTimer.current);
    };
  }, [loadSettings]);

  const reloadSoon = () => {
    if (mounted.current) refreshTimer.current = setTimeout(loadSettings, 1000);
  };

  return { settings, pending, loaded, reloadSoon };
}

/** The value on the device now: the live state under the state variable the
 *  server serves for the setting when the device reports it, else what the
 *  last read of the settings said. */
function currentValueOf(
  liveState: Record<string, unknown>,
  deviceId: string,
  def: DeviceSettingValue | undefined,
): unknown {
  if (!def) return undefined;
  const stateKey = `device.${deviceId}.${def.state_key}`;
  return stateKey in liveState ? liveState[stateKey] : def.current_value;
}

export function DeviceSettingsSection({ deviceId, connected }: { deviceId: string; connected: boolean }) {
  const liveState = useConnectionStore((s) => s.liveState);
  const { settings, pending: pendingSettings, loaded, reloadSoon } = useDeviceSettings(deviceId);

  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const [saving, setSaving] = useState<string | null>(null);
  const [saveResult, setSaveResult] = useState<SaveResult | null>(null);

  const settingKeys = Object.keys(settings);
  if (!loaded || settingKeys.length === 0) return null;

  const handleStartEdit = (key: string) => {
    const def = settings[key];
    const current = currentValueOf(liveState, deviceId, def);
    // A secret is never seeded from a default.
    const fallback = isSecretSetting(key, def) ? "" : def?.default;
    setEditingKey(key);
    setEditValue(settingStartText(def, current ?? fallback));
    setSaveResult(null);
  };

  const handleSave = async (key: string) => {
    const reading = readSettingValue(settings[key], editValue);
    if (!reading.ok) {
      setSaveResult({ key, success: false, error: reading.error });
      return;
    }
    setSaving(key);
    setSaveResult(null);
    const written = await writeSetting(deviceId, key, reading.value);
    setSaving(null);
    if (written.outcome === "failed") {
      setSaveResult({ key, success: false, error: written.error });
      return;
    }
    if (written.outcome === "login_not_queued") {
      setSaveResult({ key, success: false, error: LOGIN_WAITS });
      return;
    }
    const queued = written.outcome === "queued";
    setSaveResult({ key, success: true, queued });
    setEditingKey(null);
    reloadSoon();
    // Queuing saved the project: bring the tab to it, or its next save is
    // refused as another session's.
    if (queued) await syncDeviceFromServer(deviceId);
  };

  const handleCancel = () => {
    setEditingKey(null);
    setSaveResult(null);
  };

  return (
    <div style={{ marginBottom: "var(--space-xl)" }}>
      <h3 style={{ ...sectionTitleStyle, display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
        <Settings size={14} /> Device Settings
      </h3>
      <div style={{ ...surfaceStyle, overflow: "hidden" }}>
        {settingKeys.map((key) => (
          <SettingRow
            key={key}
            settingKey={key}
            def={settings[key]}
            currentValue={currentValueOf(liveState, deviceId, settings[key])}
            pending={key in pendingSettings}
            pendingValue={pendingSettings[key]}
            connected={connected}
            editor={
              editingKey === key
                ? {
                    value: editValue,
                    onChange: setEditValue,
                    saving: saving === key,
                    onSave: () => handleSave(key),
                    onCancel: handleCancel,
                  }
                : null
            }
            result={saveResult?.key === key ? saveResult : null}
            onStartEdit={() => handleStartEdit(key)}
          />
        ))}
      </div>
    </div>
  );
}

interface EditorProps {
  value: string;
  onChange: (value: string) => void;
  saving: boolean;
  onSave: () => void;
  onCancel: () => void;
}

function SettingRow({
  settingKey,
  def,
  currentValue,
  pending,
  pendingValue,
  connected,
  editor,
  result,
  onStartEdit,
}: {
  settingKey: string;
  def: DeviceSettingValue | undefined;
  currentValue: unknown;
  pending: boolean;
  pendingValue: unknown;
  connected: boolean;
  /** The edit box's state while this row is being edited, else null. */
  editor: EditorProps | null;
  result: SaveResult | null;
  onStartEdit: () => void;
}) {
  const help = String(def?.help ?? "");
  const secret = isSecretSetting(settingKey, def);
  return (
    <div style={{ padding: "var(--space-md)", borderBottom: "1px solid var(--border-color)" }}>
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: "var(--font-size-sm)", fontWeight: 500 }}>{String(def?.label ?? settingKey)}</div>
          {help && (
            <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 2 }}>{help}</div>
          )}
        </div>
        {/* Called, not mounted as components: both draw a div whose third
            child is a button, so React keeps that button as Edit turns
            into Cancel and back, and keyboard focus stays on it. */}
        {editor
          ? settingEditor(def, secret, editor)
          : settingReading({ def, secret, currentValue, pending, pendingValue, connected, onStartEdit })}
      </div>
      {result && <SaveResultLine result={result} />}
    </div>
  );
}

/** The value on the device, a pending mark, and the edit button, which for
 *  a login waits for the device to be connected. */
function settingReading({
  def,
  secret,
  currentValue,
  pending,
  pendingValue,
  connected,
  onStartEdit,
}: {
  def: DeviceSettingValue | undefined;
  secret: boolean;
  currentValue: unknown;
  pending: boolean;
  pendingValue: unknown;
  connected: boolean;
  onStartEdit: () => void;
}) {
  const known = currentValue != null;
  const editable = connected || !secret;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
      <span
        style={{
          fontFamily: "var(--font-mono)",
          fontSize: "var(--font-size-sm)",
          color: known ? "var(--text-primary)" : "var(--text-muted)",
        }}
      >
        {!known ? "(not set)" : secret ? MASKED_VALUE : settingValueText(def, currentValue)}
      </span>
      {pending && <PendingMark def={def} value={pendingValue} connected={connected} />}
      <button
        onClick={onStartEdit}
        disabled={!editable}
        title={editable ? "Edit setting" : LOGIN_WAITS}
        style={{
          padding: "2px 8px",
          borderRadius: "var(--border-radius)",
          background: "var(--bg-hover)",
          fontSize: "var(--font-size-sm)",
          opacity: editable ? 1 : 0.4,
        }}
      >
        <Pencil size={12} />
      </button>
    </div>
  );
}

function SaveResultLine({ result }: { result: SaveResult }) {
  return (
    <div
      style={{
        marginTop: "var(--space-xs)",
        fontSize: 11,
        color: result.success ? "var(--color-success)" : "var(--color-error)",
      }}
    >
      {result.success ? (result.queued ? QUEUED_FOR_RECONNECT : "Setting saved successfully") : `Error: ${result.error}`}
    </div>
  );
}

/** A value sent but not yet reported back by the device. */
function PendingMark({ def, value, connected }: { def: DeviceSettingValue | undefined; value: unknown; connected: boolean }) {
  const text = settingValueText(def, value);
  return (
    <span
      style={{
        fontSize: 10,
        color: "var(--accent)",
        padding: "1px 6px",
        borderRadius: "var(--border-radius)",
        background: "var(--accent-dim)",
      }}
      title={
        connected
          ? `Pending: ${text}. Sent, but the device has not reported it back yet. It will be sent again on the next connection.`
          : `Queued: ${text}, sent when the device reconnects`
      }
    >
      pending
    </span>
  );
}

const editorButtonStyle = {
  padding: "2px 6px",
  borderRadius: "var(--border-radius)",
  fontSize: "var(--font-size-sm)",
  display: "flex",
  alignItems: "center",
} as const;

function settingEditor(def: DeviceSettingValue | undefined, secret: boolean, { value, onChange, saving, onSave, onCancel }: EditorProps) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "var(--space-xs)" }}>
      <SettingInput def={def} secret={secret} value={value} onChange={onChange} onSave={onSave} onCancel={onCancel} />
      <button
        onClick={onSave}
        disabled={saving}
        title="Save"
        style={{ ...editorButtonStyle, background: "var(--color-success-bg)", color: "var(--color-success)" }}
      >
        {saving ? <Loader2 size={14} style={{ animation: "spin 1s linear infinite" }} /> : <Check size={14} />}
      </button>
      <button onClick={onCancel} title="Cancel" style={{ ...editorButtonStyle, background: "var(--bg-hover)" }}>
        <X size={14} />
      </button>
    </div>
  );
}

const selectStyle = { fontSize: "var(--font-size-sm)", padding: "2px 6px" } as const;

type InputProps = {
  def: DeviceSettingValue | undefined;
  /** A login: a password box the browser does not fill. */
  secret: boolean;
  value: string;
  onChange: (value: string) => void;
  onSave: () => void;
  onCancel: () => void;
};

/** The box for one setting's type: Yes / No for a switch, the declared
 *  choices for a choice, else a text or number box. */
function SettingInput(props: InputProps) {
  const fieldType = String(props.def?.type ?? "string");
  const values = props.def?.values as unknown[] | undefined;
  if (fieldType === "boolean") {
    return (
      <select value={props.value} onChange={(e) => props.onChange(e.target.value)} style={selectStyle}>
        <BooleanOptions />
      </select>
    );
  }
  if (fieldType === "enum" && values) {
    return (
      <select value={props.value} onChange={(e) => props.onChange(e.target.value)} style={selectStyle}>
        {normalizeOptionList(values).map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
    );
  }
  return <SettingTextBox {...props} fieldType={fieldType} />;
}

/** A number box carries the setting's range (its placeholder says it) and
 *  whole steps for an integer; a secret is a password box the browser does
 *  not fill; anything else is a text box. */
function boxAttributes(def: DeviceSettingValue | undefined, fieldType: string, secret: boolean) {
  const min = def?.min;
  const max = def?.max;
  const ranged = min !== undefined && max !== undefined;
  return {
    type: secret ? "password" : isNumericType(fieldType) ? "number" : "text",
    autoComplete: secret ? "new-password" : undefined,
    min,
    max,
    step: fieldType === "integer" ? 1 : undefined,
    placeholder: ranged ? `${min}-${max}` : undefined,
  };
}

/** Enter saves, Escape cancels. */
function SettingTextBox({ def, secret, value, onChange, onSave, onCancel, fieldType }: InputProps & { fieldType: string }) {
  return (
    <input
      value={value}
      onChange={(e) => onChange(e.target.value)}
      {...boxAttributes(def, fieldType, secret)}
      style={{ ...selectStyle, width: 180 }}
      autoFocus
      onKeyDown={(e) => {
        if (e.key === "Enter") onSave();
        if (e.key === "Escape") onCancel();
      }}
    />
  );
}
