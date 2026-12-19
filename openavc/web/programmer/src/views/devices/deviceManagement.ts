/**
 * THE rule for which devices the Programmer may edit, duplicate or delete,
 * asked by the device page (its Edit, Duplicate and Delete) and the device
 * list (its bulk Delete).
 *
 * Product hardware is never managed here, and only the running system says
 * which device is product hardware. So:
 *
 * - until it first answers, nothing is offered;
 * - a device it runs may be managed unless it is product hardware;
 * - a device it does not have (its driver failed while loading) still may be,
 *   so it can be fixed or removed;
 * - when it cannot be asked at all, every device may be: the server refuses
 *   to remove product hardware itself, and a page that offered nothing would
 *   leave a device whose read keeps failing with no way to fix it.
 *
 * Once it has answered, a later read that fails keeps that answer; the
 * callers hold on to the last one they had.
 */
import type { DeviceInfo } from "../../api/types";

/** What the running system has said about one device. */
export type DeviceAnswer =
  | { kind: "waiting" }
  | { kind: "running"; ownership?: string }
  | { kind: "not_running" }
  | { kind: "read_failed" };

/** Whether the Programmer may edit, duplicate or delete the device. */
export function mayManageDevice(answer: DeviceAnswer): boolean {
  switch (answer.kind) {
    case "waiting":
      return false;
    case "running":
      return answer.ownership !== "manufacturer";
    case "not_running":
    case "read_failed":
      return true;
  }
}

/** The device page's answer, from its own read of the device
 *  (`useDeviceInfo`): the device, a 404, or a read that settled without
 *  either. */
export function answerFromDeviceRead(
  info: Pick<DeviceInfo, "ownership"> | null,
  notRunning: boolean,
  answered: boolean,
): DeviceAnswer {
  if (info) return { kind: "running", ownership: info.ownership };
  if (notRunning) return { kind: "not_running" };
  return answered ? { kind: "read_failed" } : { kind: "waiting" };
}

/** What the device list's read of every device (GET /api/devices) came to:
 *  each device's ownership by id, `"failed"` when it could not be read and
 *  never had been, `null` until it settles. */
export type DeviceListRead = ReadonlyMap<string, string | undefined> | "failed" | null;

/** One device's answer, from the device list's read. */
export function answerFromDeviceList(read: DeviceListRead, deviceId: string): DeviceAnswer {
  if (read === null) return { kind: "waiting" };
  if (read === "failed") return { kind: "read_failed" };
  return read.has(deviceId)
    ? { kind: "running", ownership: read.get(deviceId) }
    : { kind: "not_running" };
}
