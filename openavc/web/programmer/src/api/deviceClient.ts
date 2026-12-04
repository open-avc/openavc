import type {
  ChildEntitiesByTypeResponse,
  ChildEntitiesListResponse,
  ChildEntityDetailResponse,
  ChildEntityRefreshResponse,
  DeviceConnectionTest,
  DeviceInfo,
  DeviceSettingValue,
  OwnProtocolRows,
} from "./types";
import { request } from "./base";

// --- Devices ---

export async function listDevices(): Promise<DeviceInfo[]> {
  return (await request<{ devices: DeviceInfo[] }>("/devices")).devices;
}

export async function getDevice(id: string): Promise<DeviceInfo> {
  return request(`/devices/${id}`);
}

/** `saved` names the params that hold a value saved on this system in the
 *  step or action being tested; the server fills each one in where the
 *  driver marks it secret (components/shared/savedParams.ts). */
export async function sendCommand(
  deviceId: string,
  command: string,
  params: Record<string, unknown> = {},
  saved?: string[],
): Promise<{ success: boolean; result: unknown }> {
  return request(`/devices/${deviceId}/command`, {
    method: "POST",
    body: JSON.stringify(saved?.length ? { command, params, saved } : { command, params }),
  });
}

export async function sendRaw(
  deviceId: string,
  data: string
): Promise<{ status: string; device_id: string }> {
  return request(`/devices/${deviceId}/send-raw`, {
    method: "POST",
    body: JSON.stringify({ data }),
  });
}

// --- IR bridges ---

export async function irEmit(
  bridgeId: string,
  payload: { port: string; pronto: string; repeat?: number }
): Promise<{ success: boolean; result: unknown }> {
  return request(`/devices/${bridgeId}/ir-emit`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function irImport(
  bridgeId: string,
  wire: string
): Promise<{ pronto: string }> {
  return request(`/devices/${bridgeId}/ir-import`, {
    method: "POST",
    body: JSON.stringify({ wire }),
  });
}

// --- IR code database (IRDB) search ---

export interface IrDbFunction {
  name: string;
  protocol: string;
  device: number;
  subdevice: number;
  function: number;
  supported: boolean;
  pronto: string | null;
  error: string | null;
}

export interface IrDbDevice {
  brand: string;
  type: string;
  device: number;
  subdevice: number;
  path: string;
}

interface IrDbMeta {
  notice: string;
  homepage: string;
  issues: string;
}

export async function irDbBrands(): Promise<{ brands: string[] } & IrDbMeta> {
  return request(`/ir-db/brands`);
}

export async function irDbDevices(
  brand: string
): Promise<{ brand: string; devices: IrDbDevice[] } & IrDbMeta> {
  return request(`/ir-db/devices?brand=${encodeURIComponent(brand)}`);
}

export async function irDbFunctions(
  path: string
): Promise<{ path: string; functions: IrDbFunction[] } & IrDbMeta> {
  return request(`/ir-db/functions?path=${encodeURIComponent(path)}`);
}

export async function invokeDeviceAction(
  deviceId: string,
  actionId: string,
  params: Record<string, unknown> = {},
  files: Record<string, string> = {},
): Promise<{ success?: boolean; result?: unknown; action_id: string; run_id?: string; status?: string }> {
  return request(`/devices/${deviceId}/actions/${actionId}`, {
    method: "POST",
    body: JSON.stringify({ params, files }),
  });
}

/** A setup run's last `action.progress` message, as the server kept it. */
export interface SetupRunProgress {
  device_id: string;
  action_id?: string;
  run_id: string;
  step: string;
  pct: number | null;
  status: string;
  error?: string;
  result?: unknown;
}

/** How a setup run stands: running, done or error. A run from before the
 *  server restarted answers as an error that says it was interrupted. */
export async function getSetupRun(deviceId: string, runId: string): Promise<SetupRunProgress> {
  const body = await request<{ run: SetupRunProgress }>(
    `/devices/${encodeURIComponent(deviceId)}/setup-runs/${encodeURIComponent(runId)}`,
  );
  return body.run;
}

export async function updateDevice(
  deviceId: string,
  data: { name?: string; driver?: string; config?: Record<string, unknown> }
): Promise<{ status: string; device_id: string }> {
  // PATCH: the body is a partial edit merged into the stored device, which is
  // what the server does — PUT would promise a full replacement.
  return request(`/devices/${deviceId}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

/** The rows of a device's own protocol as the server reads them, each with
 *  every reason the device cannot use it: `config` is the page's copy of the
 *  device's settings, or left out for the saved ones. */
export async function readOwnProtocol(
  deviceId: string,
  config?: Record<string, unknown>
): Promise<OwnProtocolRows> {
  return request(`/devices/${encodeURIComponent(deviceId)}/own-protocol`, {
    method: "POST",
    body: JSON.stringify(config ? { config } : {}),
  });
}

export async function deleteDevice(
  deviceId: string
): Promise<{ status: string; device_id: string }> {
  return request(`/devices/${deviceId}`, { method: "DELETE" });
}

export async function testDeviceConnection(
  deviceId: string
): Promise<DeviceConnectionTest> {
  return request(`/devices/${deviceId}/test`, { method: "POST" });
}

export async function reconnectDevice(
  deviceId: string
): Promise<{ status: string; device_id: string }> {
  return request(`/devices/${deviceId}/reconnect`, { method: "POST" });
}

export async function pauseDevice(
  deviceId: string
): Promise<{ status: string; device_id: string }> {
  return request(`/devices/${deviceId}/pause`, { method: "POST" });
}

export async function resumeDevice(
  deviceId: string
): Promise<{ status: string; device_id: string }> {
  return request(`/devices/${deviceId}/resume`, { method: "POST" });
}

// --- Device Settings ---

/** Why a queued value did not land when it was last sent: the send failed
 *  (`error`, a sentence to show), else the device reported `reported`
 *  instead (null: nothing). */
export interface PendingFailure {
  reported: unknown;
  error: string | null;
}

/** The device's settings with their current values, the values queued for
 *  it that have not landed yet (`pending`, key -> value), and why each sent
 *  one did not (`pending_failures`). */
export async function getDeviceSettings(
  deviceId: string
): Promise<{
  device_id: string;
  settings: Record<string, DeviceSettingValue>;
  pending?: Record<string, unknown>;
  pending_failures?: Record<string, PendingFailure>;
}> {
  return request(`/devices/${deviceId}/settings`);
}

/** Take one setting's value off the device's queue, unsent; the project is
 *  saved without it. */
export async function removePendingSetting(
  deviceId: string,
  settingKey: string
): Promise<{ device_id: string; key: string; removed: boolean; pending: Record<string, unknown> }> {
  return request(`/devices/${deviceId}/settings/pending/${settingKey}`, { method: "DELETE" });
}

/** Write one setting through the server's setting door: sent to the device
 *  when it takes commands, else queued for its next connect (`queued`), the
 *  project saved with the queue. A login for a device that is away is
 *  refused with the code `login_not_queued`. */
export async function setDeviceSetting(
  deviceId: string,
  settingKey: string,
  value: unknown
): Promise<{ success: boolean; device_id: string; key: string; value: unknown; queued: boolean }> {
  return request(`/devices/${deviceId}/settings/${settingKey}`, {
    method: "PUT",
    body: JSON.stringify({ value }),
  });
}

// --- Connection Table (Site Config) ---

export async function getConnections(): Promise<Record<string, Record<string, unknown>>> {
  return (
    await request<{ connections: Record<string, Record<string, unknown>> }>("/connections")
  ).connections;
}

export async function updateConnection(
  deviceId: string,
  overrides: Record<string, unknown>
): Promise<{ status: string; device_id: string }> {
  return request(`/connections/${deviceId}`, {
    method: "PUT",
    body: JSON.stringify(overrides),
  });
}

export async function updateConnectionsBulk(
  table: Record<string, Record<string, unknown>>
): Promise<{ status: string; count: number; skipped: string[] }> {
  // `skipped` lists device ids in the table that don't exist in the project —
  // the server keeps the known entries and drops these rather than persisting
  // orphaned connection rows.
  return request("/connections", {
    method: "PUT",
    body: JSON.stringify(table),
  });
}

export async function deleteConnection(
  deviceId: string
): Promise<{ status: string; device_id: string }> {
  return request(`/connections/${deviceId}`, { method: "DELETE" });
}

export async function exportConnections(): Promise<Record<string, Record<string, unknown>>> {
  return request("/connections/export");
}

export async function importConnections(
  table: Record<string, Record<string, unknown>>
): Promise<{ status: string; count: number; skipped: string[] }> {
  // `skipped` lists imported ids that match no device in the project (e.g. a
  // site config exported from a different room) — kept entries are applied,
  // these are reported rather than written as orphaned rows.
  return request("/connections/import", {
    method: "POST",
    body: JSON.stringify(table),
  });
}

// --- Child Entities ---

export async function listChildEntities(
  deviceId: string,
): Promise<ChildEntitiesListResponse> {
  return request(`/devices/${deviceId}/children`);
}

export async function listChildEntitiesByType(
  deviceId: string,
  childType: string,
): Promise<ChildEntitiesByTypeResponse> {
  return request(`/devices/${deviceId}/children/${childType}`);
}

export async function getChildEntity(
  deviceId: string,
  childType: string,
  localId: number | string,
): Promise<ChildEntityDetailResponse> {
  return request(
    `/devices/${deviceId}/children/${childType}/${encodeURIComponent(localId)}`,
  );
}

export async function patchChildEntity(
  deviceId: string,
  childType: string,
  localId: number | string,
  patch: { label?: string; config?: Record<string, unknown> },
): Promise<ChildEntityDetailResponse> {
  return request(
    `/devices/${deviceId}/children/${childType}/${encodeURIComponent(localId)}`,
    {
      method: "PATCH",
      body: JSON.stringify(patch),
    },
  );
}

export async function refreshChildEntities(
  deviceId: string,
): Promise<ChildEntityRefreshResponse> {
  return request(`/devices/${deviceId}/children/refresh`, { method: "POST" });
}


// --- Orphaned Device Retry ---

export async function retryOrphanedDevice(
  deviceId: string
): Promise<{ status: string; device_id: string; detail?: string }> {
  return request(`/devices/${deviceId}/retry`, { method: "POST" });
}

// --- Missing Drivers (orphaned devices waiting for a driver install) ---

export interface CommunityMatch {
  id: string;
  name: string;
  manufacturer: string;
  category: string;
  file_url: string;
  min_platform_version: string | null;
}

export interface MissingDriver {
  built_in_equipment?: { model: string; device_names: string[] };
  driver_id: string;
  device_ids: string[];
  community_match: CommunityMatch | null;
  /** Present only when the driver's file is installed but did not load: why. */
  load_error?: string;
}

/** OpenAVC's own SSH public key. Key sign-in uses it when a device's key
 *  path is blank; the device's account must trust this key. */
export interface SshPublicKey {
  /** One OpenSSH authorized_keys line: type, key, comment. */
  public_key: string;
  /** "SHA256:..." as ssh-keygen -l and most devices show it. */
  fingerprint: string;
  key_type: string;
  bits: number;
}

export async function getSshPublicKey(): Promise<SshPublicKey> {
  return request<SshPublicKey>("/devices/ssh-key");
}

export async function listMissingDrivers(): Promise<MissingDriver[]> {
  const data = await request<{ missing: MissingDriver[] }>("/devices/missing-drivers");
  return data.missing;
}

export async function installMissingDrivers(
  driverIds: string[]
): Promise<{
  installed: string[];
  failed: { driver_id: string; error: string }[];
  activated_devices: string[];
}> {
  return request("/devices/install-missing", {
    method: "POST",
    body: JSON.stringify({ driver_ids: driverIds }),
  });
}
