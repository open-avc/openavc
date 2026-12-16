// How a message from the simulator changes the device card it names: one
// update for each message type that changes a device, built from the message
// alone. useSimStore applies it to the device the message names.
import type { CapacityInfo, DeviceInfo, SingleClientInfo } from "./api";

export interface SimMessage {
  type: string;
  timestamp: number;
  device_id?: string;
  [key: string]: unknown;
}

export type DeviceUpdate = (device: DeviceInfo) => DeviceInfo;

const CAPACITY_FIELDS = [
  "enabled", "rx_buffer", "process_ms", "on_overflow", "source", "declared", "bytes_lost",
] as const;

const SINGLE_CLIENT_FIELDS = ["mode", "declared", "source", "open", "ignored", "refused"] as const;

function picked(msg: SimMessage, keys: readonly string[]): Record<string, unknown> {
  const fields: Record<string, unknown> = {};
  for (const key of keys) {
    if (key in msg) fields[key] = msg[key];
  }
  return fields;
}

function withError(device: DeviceInfo, mode: string, active: boolean): DeviceInfo {
  const errors = new Set(device.active_errors);
  if (active) errors.add(mode);
  else errors.delete(mode);
  return { ...device, active_errors: Array.from(errors) };
}

const UPDATES = new Map<string, (msg: SimMessage) => DeviceUpdate | null>([
  ["state", (msg) => (d) => ({ ...d, state: { ...d.state, [msg.key as string]: msg.value } })],
  // The whole list, sent when a device's controls change while it runs (a
  // GPIO device's lines appear as its driver claims them).
  ["controls", (msg) => {
    if (!Array.isArray(msg.controls)) return null;
    const controls = msg.controls as DeviceInfo["controls"];
    return (d) => ({ ...d, controls });
  }],
  ["error", (msg) => (d) => withError(d, msg.mode as string, Boolean(msg.active))],
  // The whole capacity record (bytes lost included), sent whenever it
  // changes; the device's transport kind is not in it.
  ["capacity", (msg) => {
    const fields = picked(msg, CAPACITY_FIELDS) as Partial<CapacityInfo>;
    return (d) => (d.capacity ? { ...d, capacity: { ...d.capacity, ...fields } } : d);
  }],
  // The whole record, sent whenever the mode or a connection changes.
  ["single_client", (msg) => {
    const fields = picked(msg, SINGLE_CLIENT_FIELDS) as Partial<SingleClientInfo>;
    return (d) => (d.single_client ? { ...d, single_client: { ...d.single_client, ...fields } } : d);
  }],
]);

/** The change `msg` makes to the device it names, or null for a message that
 *  changes no device (the protocol log, one naming no device). */
export function deviceUpdate(msg: SimMessage): DeviceUpdate | null {
  if (!msg.device_id) return null;
  const build = UPDATES.get(msg.type);
  return build ? build(msg) : null;
}
