/**
 * A value queued for a device that has not landed, on its setting's row in
 * Device Settings: the pending mark, a button that takes the value off the
 * queue unsent, and, when the value was sent and did not land, why (the
 * server's `pending_failures`): what the device reported instead, that it
 * reported nothing, or the server's sentence for a send that failed. The
 * server sends the value again on the next connection until it lands or is
 * removed. Removing one saves the project, so the tab is brought to it, as a
 * queued write brings it.
 */
import { Trash2 } from "lucide-react";
import type { PendingFailure } from "../../api/deviceClient";
import { parseApiError } from "../../api/errors";
import * as api from "../../api/restClient";
import type { DeviceSettingValue } from "../../api/types";
import { settingValueText } from "../../components/shared/paramOptions";
import { syncDeviceFromServer } from "../../store/projectStore";

const SENT_AGAIN = "It will be sent again on the next connection.";

/** A sentence ended with a full stop when it has none. */
function sentence(text: string): string {
  return /[.!?]$/.test(text.trim()) ? text.trim() : `${text.trim()}.`;
}

/** Why the queued `value` did not land, as the row says it. */
export function failureText(def: DeviceSettingValue | undefined, value: unknown, failure: PendingFailure): string {
  if (failure.error) return `${sentence(failure.error)} ${SENT_AGAIN}`;
  const sent = settingValueText(def, value);
  const reported = failure.reported == null ? "nothing back" : settingValueText(def, failure.reported);
  return `Sent ${sent}, but the device reported ${reported}. ${SENT_AGAIN}`;
}

/** What a row shows after it asked for something: here, a removal that failed. */
type RowResult = { key: string; success: boolean; error?: string };

/** Removes a setting's queued value on the device `deviceId`: the returned
 *  function asks the server, then reads the settings again (`reload`) and
 *  brings the tab to the saved project; a failure is shown on the row
 *  (`show`), which it clears first. */
export function queuedValueRemover(
  deviceId: string,
  reload: () => void,
  show: (result: RowResult | null) => void,
) {
  return async (key: string) => {
    show(null);
    try {
      await api.removePendingSetting(deviceId, key);
    } catch (e) {
      show({ key, success: false, error: parseApiError(e) });
      return;
    }
    reload();
    await syncDeviceFromServer(deviceId);
  };
}

/** The pending mark and the button that removes the queued value. */
export function PendingMark({
  def,
  value,
  connected,
  failed,
  onRemove,
}: {
  def: DeviceSettingValue | undefined;
  value: unknown;
  connected: boolean;
  /** The row says why the value did not land. */
  failed: boolean;
  onRemove: () => void;
}) {
  const text = settingValueText(def, value);
  let title = `Queued: ${text}, sent when the device reconnects`;
  if (failed) title = `Pending: ${text}`;
  else if (connected) title = `Pending: ${text}. Sent, but the device has not reported it back yet. ${SENT_AGAIN}`;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 2 }}>
      <span
        style={{
          fontSize: 10,
          color: "var(--accent)",
          padding: "1px 6px",
          borderRadius: "var(--border-radius)",
          background: "var(--accent-dim)",
        }}
        title={title}
      >
        pending
      </span>
      <button
        onClick={onRemove}
        aria-label="Remove queued value"
        title="Remove queued value"
        style={{ padding: "2px 4px", borderRadius: "var(--border-radius)", display: "flex", alignItems: "center" }}
      >
        <Trash2 size={12} />
      </button>
    </span>
  );
}

/** Why a queued value did not land, under its setting's row. */
export function PendingFailureLine({
  def,
  value,
  failure,
}: {
  def: DeviceSettingValue | undefined;
  value: unknown;
  failure: PendingFailure;
}) {
  return (
    <div style={{ marginTop: "var(--space-xs)", fontSize: 11, color: "var(--color-warning)" }}>
      {failureText(def, value, failure)}
    </div>
  );
}
