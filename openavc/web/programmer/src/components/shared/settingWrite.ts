/**
 * Writing one device setting from the Programmer. The server's setting door
 * (`PUT /api/devices/{id}/settings/{key}`) sends the value when the device
 * takes commands, queues it for the device's next connect when the device is
 * away, and answers which: the device page and the Device Setup dialog both
 * ask `writeSetting` and show that answer, rather than guessing from whether
 * the device looks connected. A queued value saved the project, so the
 * caller brings its tab to the saved project (`syncDeviceFromServer`).
 */
import * as api from "../../api/restClient";
import { apiErrorCode, parseApiError } from "../../api/errors";

/** What a value written while the device is away says, on every screen. */
export const QUEUED_FOR_RECONNECT = "Queued: sent when the device reconnects";

/** The setting door's answer: sent, queued for the next connect, a login it
 *  would not queue for a device that is away, or the failure's sentence. */
export type SettingWriteResult =
  | { outcome: "sent" | "queued" | "login_not_queued" }
  | { outcome: "failed"; error: string };

export async function writeSetting(deviceId: string, key: string, value: unknown): Promise<SettingWriteResult> {
  try {
    const answer = await api.setDeviceSetting(deviceId, key, value);
    return { outcome: answer.queued ? "queued" : "sent" };
  } catch (e) {
    if (apiErrorCode(e) === "login_not_queued") return { outcome: "login_not_queued" };
    return { outcome: "failed", error: parseApiError(e) };
  }
}
