import type {
  DriverInfo,
  DriverDefinition,
  CommunityDriver,
  InstalledDriver,
  PythonDriverInfo,
} from "./types";
import { BASE, request } from "./base";
import type { ArrivedCollections } from "./collectionsClient";
import { downloadFromApi } from "./downloadFile";

// --- Drivers ---

const driverListListeners = new Set<(drivers: DriverInfo[]) => void>();

/** Hear every driver list this page fetches, as it arrives; returns the
 *  unsubscribe. The unsaved-changes copy (store/projectDraft.ts) reads which
 *  settings are secret from the same list a device form was drawn from. */
export function onDriverList(listener: (drivers: DriverInfo[]) => void): () => void {
  driverListListeners.add(listener);
  return () => driverListListeners.delete(listener);
}

export async function listDrivers(): Promise<DriverInfo[]> {
  const drivers = (await request<{ drivers: DriverInfo[] }>("/drivers")).drivers;
  for (const listener of driverListListeners) listener(drivers);
  return drivers;
}

// --- Driver Definitions ---

/** What a definition save answers: the revision of the file it stored. */
export interface DefinitionSaved {
  status: string;
  driver_id: string;
  revision: string;
}

export async function listDriverDefinitions(): Promise<DriverDefinition[]> {
  return (
    await request<{ definitions: DriverDefinition[] }>("/driver-definitions")
  ).definitions;
}

export async function getDriverDefinition(
  id: string
): Promise<DriverDefinition> {
  return request(`/driver-definitions/${id}`);
}

/** Create a driver. One made from another, `copyOf`, starts with its collections. */
export async function createDriverDefinition(
  definition: DriverDefinition,
  copyOf = "",
): Promise<DefinitionSaved> {
  return request(`/driver-definitions${copyOf ? `?copy_of=${encodeURIComponent(copyOf)}` : ""}`, {
    method: "POST",
    body: JSON.stringify(definition),
  });
}

/**
 * Replace a saved definition. `readAt` is the revision the copy being saved
 * was opened at: a save from a copy another session has saved over since is
 * refused (409, code `driver_changed`, the revision on disk as `revision`).
 * Left out, the save replaces whatever is there (an import over a driver).
 */
export async function updateDriverDefinition(
  id: string,
  definition: DriverDefinition,
  readAt?: string | null,
): Promise<DefinitionSaved> {
  const body = readAt ? { ...definition, _revision: readAt } : definition;
  return request(`/driver-definitions/${id}`, {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

export async function deleteDriverDefinition(
  id: string
): Promise<{ status: string; driver_id: string }> {
  return request(`/driver-definitions/${id}`, { method: "DELETE" });
}

/** One problem with a draft, as the platform's own rules describe it. */
export interface DriverValidationIssue {
  severity: "error" | "warning";
  message: string;
  /** Where in the definition it belongs — "commands.mute", "config_schema.host",
   *  "responses[2]", or "" for a rule about the whole driver. The Driver
   *  Builder maps this to a tab; it is the only location the editor needs. */
  path: string;
}

/**
 * Ask the server what is wrong with a driver draft, without saving it.
 *
 * The driver contract has exactly one implementation, and it is this one — the
 * same rules the save route runs. The Driver Builder used to carry a second
 * copy in TypeScript, which is how a draft could be valid to the editor and
 * refused on save (and the reverse: a shipped driver the editor would not open).
 */
export async function validateDriverDefinition(
  definition: DriverDefinition,
): Promise<{ issues: DriverValidationIssue[] }> {
  return request("/driver-definitions/validate", {
    method: "POST",
    body: JSON.stringify(definition),
  });
}

/**
 * The definition a driver file's text holds, read by the server as the
 * platform reads it (YAML 1.1, where a bare on or off is a boolean; a JSON
 * file as JSON). The Builder's import asks this instead of parsing the file
 * itself, so what it imports is what the driver runs as. A 422 carries the
 * sentence for text that holds no definition.
 */
export async function parseDriverFile(text: string): Promise<{ definition: DriverDefinition }> {
  return request("/driver-definitions/parse", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export interface TestCommandResult {
  success: boolean;
  sent: string | null;
  received: string[];
  state_changes: Record<string, unknown>;
  error: string | null;
  /**
   * Driver-contract faults the test tripped, each as a sentence: state the
   * driver wrote without declaring it in `state_variables`, a response rule
   * that failed on the reply, a reply value that did not convert to its
   * declared type, a status value not of its declared type, a reply whose
   * channel or zone could not be found, a command the driver does not have.
   * Any one fails the test. Distinct from `error`,
   * which is about the exchange with the device: these mean the exchange
   * worked and the driver's own declarations are wrong. Absent on the raw
   * send-and-wait path, which runs no driver.
   */
  contract_errors?: string[];
  /**
   * Replies the device sent that no response rule matched, as text (an OSC
   * message as its address and arguments). The runtime drops these, so this
   * is how an author tells a missing rule from a rule that did not fit.
   * Absent on the raw send-and-wait path, which runs no driver.
   */
  unmatched?: string[];
  /**
   * Channels or zones a reply named beyond the test's roster, each as a
   * sentence. Not a fault: a device answers for every channel it has, but the
   * status goes nowhere. It does not affect `success`. Absent on the raw
   * send-and-wait path, which runs no driver.
   */
  unregistered?: string[];
}

/**
 * What a command would put on the wire, built by the real driver runtime
 * against a transport that records instead of transmitting.
 *
 * Every field here is what the runtime produced. Rendering a preview means
 * formatting these values — never substituting placeholders or applying
 * framing in the browser, which is how the preview used to disagree with the
 * send about format specs, prefixes, escapes and packet headers.
 */
export interface DryRunResult {
  dry_run: true;
  success: boolean;
  error: string | null;
  /** Which sender the command's declared fields route it to. */
  route: "raw" | "osc" | "http" | "udp" | null;
  /**
   * raw: the decoded bytes. osc: address and typed args, read back from the
   * encoded packet. http: the request line. udp: the datagram's decoded bytes.
   */
  wire: string;
  /** The exact bytes, for raw, OSC and UDP. Null on the HTTP route. */
  wire_hex: string | null;
  /** HTTP only. */
  headers: Record<string, string> | null;
  /** HTTP only. */
  body: string | null;
  /** UDP only: every host:port the datagram went to (a magic packet goes to
   *  the broadcast address and to the device). */
  udp_targets?: string[] | null;
  /** What the command's read_back sends after it, each its own message, in
   *  order: the same forms as `wire` / `wire_hex`, plus an HTTP body. */
  read_back?: { wire: string; wire_hex: string | null; body?: string | null }[];
}

export interface TestCommandRequest {
  host: string;
  /** Numeric port for IP transports; serial port path (e.g. "COM3") for serial. */
  port: number | string;
  transport: string;
  timeout?: number;
  /** Definition mode: full driver definition + which command to invoke. */
  definition?: DriverDefinition;
  command_name?: string;
  params?: Record<string, unknown>;
  config_overrides?: Record<string, unknown>;
  /** Build the command and report the wire, without connecting or sending. */
  dry_run?: boolean;
  /** Raw mode (legacy fallback) — only used when definition+command_name absent. */
  command_string?: string;
  delimiter?: string;
  /** Raw HTTP probes: the driver's HTTPS setting, so the probe goes where
   *  the driver connects (default false). */
  ssl?: boolean;
  /** Raw HTTPS probes: verify the device certificate (default true). */
  verify_ssl?: boolean;
}

export async function testDriverCommand(
  driverId: string,
  data: TestCommandRequest,
): Promise<TestCommandResult> {
  return request(`/driver-definitions/${driverId}/test-command`, {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** Ask what a command would send, without a device. */
export async function dryRunDriverCommand(
  driverId: string,
  data: TestCommandRequest,
): Promise<DryRunResult> {
  return request(`/driver-definitions/${driverId}/test-command`, {
    method: "POST",
    body: JSON.stringify({ ...data, dry_run: true }),
  });
}

export interface TestPanelConflict {
  device_id: string;
  device_name: string;
  driver: string;
  connected: boolean;
  paused: boolean;
}

/**
 * Pre-flight check: does any production device already own this connection?
 *
 * The driver test panel calls this before opening a competing session. Many
 * AV devices accept only one TCP control connection at a time, and a serial
 * port opens for one program at a time, so the test would kick the
 * production device offline. `tcp` compares host and port, `serial` the port
 * name (host is ignored); UDP and HTTP hold no session and never conflict.
 * The server compares where each device really connects: its driver's
 * default port, a transport override, a bridge's pass-through port.
 */
export async function checkConnectionConflict(
  host: string,
  port: number | string,
  transport: string,
): Promise<{ conflicts: TestPanelConflict[] }> {
  const params = new URLSearchParams({
    host,
    port: String(port),
    transport,
  });
  return request(`/driver-test-conflicts?${params.toString()}`);
}

// --- Python Drivers ---

export async function getPythonDrivers(): Promise<{ drivers: PythonDriverInfo[] }> {
  return request("/python-drivers");
}

export async function getPythonDriverSource(
  id: string
): Promise<{ driver_id: string; filename: string; source: string; revision: string }> {
  return request(`/python-drivers/${id}/source`);
}

/** What a save returns when the source does not parse, or the driver check
 *  (the rules `python -m openavc.drivers.check` holds the file to) finds
 *  something to fix. */
export interface SaveDriverSourceResult {
  /** "saved" — bytes are on disk; "error" — nothing was written. */
  status: string;
  /** Set on a refusal (Save & Reload) — why the file was not written. */
  error?: string;
  /** Set on a plain Save that persisted source that will not parse. */
  syntax_error?: string;
  /** 1-based line the parser stopped on, for the editor's error marker. */
  line?: number | null;
  /** Each problem the driver check found: the reason Save & Reload refused,
   *  or what a plain Save kept. Absent when there are none. */
  issues?: string[];
  /** The revision of the file a "saved" answer stored, which the next save
   *  names. */
  revision?: string;
}

/**
 * Save a Python driver's source.
 *
 * `requireValidSyntax` is what separates the two buttons: Save & Reload sets
 * it so the server refuses to persist source that cannot parse (the file on
 * disk keeps loading), while a plain Save leaves it off so work in progress is
 * never lost — and gets told when what it kept will not load.
 *
 * `readAt` is the revision the source was opened at: a save from a copy
 * another session has saved over since is refused by either button (409,
 * code `driver_changed`, the revision on disk as `revision`).
 */
export async function savePythonDriverSource(
  id: string,
  source: string,
  requireValidSyntax = false,
  readAt?: string | null,
): Promise<SaveDriverSourceResult> {
  return request(`/python-drivers/${id}/source`, {
    method: "PUT",
    body: JSON.stringify({
      source,
      require_valid_syntax: requireValidSyntax,
      ...(readAt ? { revision: readAt } : {}),
    }),
  });
}

export async function createPythonDriver(data: {
  id: string;
  source: string;
}): Promise<{ status: string; driver_id: string }> {
  return request("/python-drivers", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function deletePythonDriver(
  id: string
): Promise<{ status: string }> {
  return request(`/python-drivers/${id}`, { method: "DELETE" });
}

export async function reloadPythonDriver(
  id: string
): Promise<{
  status: string;
  driver_id?: string;
  devices_reconnected?: string[];
  error?: string;
  line?: number;
  old_driver_preserved?: boolean;
  /** What the driver check refuses in the driver that reloaded anyway;
   *  its Installed entry lists the same. */
  notices?: string[];
}> {
  return request(`/python-drivers/${id}/reload`, { method: "POST" });
}

// --- Community Drivers ---

/** The server could not reach the community driver library and has no copy:
 *  the message is its sentence saying so. */
export class CatalogUnreachableError extends Error {}

/** The community catalog. `refresh` fetches it now instead of answering from
 *  the server's cached copy. Throws `CatalogUnreachableError` when the server
 *  could not reach the library, which it answers as 200 with no drivers. */
export async function fetchCommunityDrivers(refresh = false): Promise<CommunityDriver[]> {
  const data = await request<{ drivers: CommunityDriver[]; error?: string | null }>(
    refresh ? "/drivers/community?refresh=1" : "/drivers/community",
  );
  if (data.error && data.drivers.length === 0) throw new CatalogUnreachableError(data.error);
  return data.drivers;
}

export async function installCommunityDriver(
  driverId: string,
  fileUrl: string,
  minPlatformVersion?: string
): Promise<{ collections?: ArrivedCollections }> {
  return request("/drivers/install", {
    method: "POST",
    body: JSON.stringify({
      driver_id: driverId,
      file_url: fileUrl,
      min_platform_version: minPlatformVersion || null,
    }),
  });
}

export async function listInstalledDrivers(): Promise<InstalledDriver[]> {
  const data = await request<{ drivers: InstalledDriver[] }>("/drivers/installed");
  return data.drivers;
}

export interface DriverUploadResult {
  status: string;
  driver_id: string;
  /** Single-file upload returns `file`; bundle upload returns `files`. */
  file?: string;
  files?: string[];
  activated_devices: string[];
  /** What is wrong in the driver file, which loaded anyway (the same as its
   *  Installed entry's load_notices). */
  notices?: string[];
  /** What became of the collections it came with; a bundle's only. */
  collections?: ArrivedCollections;
}

async function _parseUploadError(res: Response): Promise<string> {
  const body = await res.text();
  try {
    const json = JSON.parse(body);
    if (json && typeof json.detail === "string") return json.detail;
  } catch {
    /* not JSON — fall through to raw body */
  }
  return `API ${res.status}: ${body}`;
}

/** Upload a single driver file (.py or .avcdriver) into driver_repo/. */
export async function uploadDriver(file: File): Promise<DriverUploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${BASE}/drivers/upload`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) throw new Error(await _parseUploadError(res));
  return res.json();
}

/** Upload a driver as a .zip bundle (main + optional _discovery / _sim companions and its collections). */
export async function importDriverBundle(file: File): Promise<DriverUploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${BASE}/drivers/upload-bundle`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) throw new Error(await _parseUploadError(res));
  return res.json();
}

/** Save an installed driver with its companions as a .zip, with its collections or without. */
export const downloadDriverBundle = (driverId: string, collections = true) =>
  downloadFromApi(`/drivers/${encodeURIComponent(driverId)}/bundle?collections=${collections}`, `${driverId}.zip`);

export async function uninstallDriver(
  driverId: string
): Promise<{ status: string; driver_id: string }> {
  return request(`/drivers/installed/${driverId}`, { method: "DELETE" });
}

export interface CommunityDriverUpdateResult {
  status: string;
  driver_id?: string;
  file?: string;
  /** Devices rebuilt on the new driver code by the update. */
  devices_reconnected?: string[];
  /** Devices on this driver that did not come back. The update itself landed. */
  devices_not_reconnected?: string[];
  /** What became of the collections it came with. */
  collections?: ArrivedCollections;
}

export async function updateCommunityDriver(
  driverId: string,
  fileUrl: string,
  minPlatformVersion?: string
): Promise<CommunityDriverUpdateResult> {
  return request(`/drivers/installed/${driverId}/update`, {
    method: "POST",
    body: JSON.stringify({
      file_url: fileUrl,
      min_platform_version: minPlatformVersion || null,
    }),
  });
}

export async function getDriverHelp(
  driverId: string
): Promise<{ driver_id: string; overview: string; setup: string }> {
  return request(`/drivers/${driverId}/help`);
}
