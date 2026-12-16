import { request } from "./base";

// --- Panel devices ---
// The tablets, phones and browsers that have asked to open the panel. A new
// device waits until it is approved once; the Programmer approves, denies,
// renames and revokes them here. The server never sends a secret or a hash.

/** Who may open the panel: `approved` (approved panels only) or `open`
 *  (anyone on the network). Anything else the server treats as approved. */
export type PanelAccessMode = "approved" | "open";

/** A stored or reported access mode, read the way the server reads it:
 *  anything other than the exact word "open" is approved, so a garbled value
 *  never shows the panel as open to everyone. */
export function panelAccessMode(value: unknown): PanelAccessMode {
  return value === "open" ? "open" : "approved";
}

export type PanelDeviceStatus = "pending" | "approved" | "denied";

export interface PanelDevice {
  id: string;
  status: PanelDeviceStatus;
  /** Blank while the device waits; set at approval (the platform and address
   *  when the approver gave none). */
  name: string;
  /** What kind of device, read from its user agent: "iPad", "Android tablet",
   *  "Windows PC", and so on; the make and model ("Lenovo TB311FU") when the
   *  OpenAVC Panel app on Android names it. */
  platform: string;
  /** The OpenAVC Panel app's version; absent for a browser. */
  app_version?: string;
  address: string;
  /** The name the device opened the panel at, when it is not one of this
   *  system's own names; empty at an address or one of its own names, and on
   *  an approved record. */
  opened_at: string;
  first_seen: string;
  last_seen: string;
  /** Six digits shown as "482-915"; only on a pending or denied record. */
  code?: string;
  approved_at?: string | null;
  approved_by?: string;
  denied_at?: string | null;
}

export interface PanelDeviceList {
  access: PanelAccessMode;
  /** True on a system that was updated with its panels connected and is
   *  still set to Anyone on the network: the Programmer says so once. */
  upgrade_notice?: boolean;
  pending: PanelDevice[];
  approved: PanelDevice[];
  denied: PanelDevice[];
}

export async function listPanelDevices(): Promise<PanelDeviceList> {
  return request<PanelDeviceList>("/panel/devices");
}

/** Dismiss the notice that a system updated with its panels connected is
 *  still open. The setting it clears is `panels.upgrade_notice`; switching
 *  Panel access to approved clears it on the server too. */
export async function dismissPanelAccessNotice(): Promise<void> {
  await request("/system/config", {
    method: "PATCH",
    body: JSON.stringify({ panels: { upgrade_notice: false } }),
  });
}

/** A blank name means the platform and address; the server fills it in. */
export async function approvePanelDevice(id: string, name: string): Promise<PanelDevice> {
  return request<PanelDevice>(`/panel/devices/${encodeURIComponent(id)}/approve`, {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export async function denyPanelDevice(id: string): Promise<PanelDevice> {
  return request<PanelDevice>(`/panel/devices/${encodeURIComponent(id)}/deny`, {
    method: "POST",
  });
}

export async function revokePanelDevice(id: string): Promise<{ status: string; panel_id: string }> {
  return request(`/panel/devices/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function renamePanelDevice(id: string, name: string): Promise<PanelDevice> {
  return request<PanelDevice>(`/panel/devices/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify({ name }),
  });
}
