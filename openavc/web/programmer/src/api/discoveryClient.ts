import { BASE, request } from "./base";

// --- Discovery ---

export type DeviceState = "identified" | "possible" | "unknown";

export type SignalTier =
  | "passive_listener"
  | "broadcast_probe"
  | "active_probe"
  | "enrichment";

export interface DiscoveryEvidence {
  tier: SignalTier;
  source: string;
  data: Record<string, unknown>;
  /** The signal in words, as the server says it: the line drawn for it. */
  text: string;
  at: number;
}

export interface IdentificationMatch {
  state: DeviceState;
  driver_id: string | null;
  candidates: string[];
  alternatives?: string[];
  source: string;
  reason: string;
  evidence: DiscoveryEvidence[];
}

export interface DiscoveredDevice {
  ip: string;
  /** What the device is called: its card's heading, the name the sort reads
   *  and the name it is added with, decided by the server. An identified
   *  device is called by its driver's name. */
  name: string;
  mac: string | null;
  hostname: string | null;
  /** The maker the scan read, else the identifying driver's. */
  manufacturer: string | null;
  /** The model string as the scan read it. */
  model: string | null;
  device_name: string | null;
  firmware: string | null;
  serial_number: string | null;
  /** The ports the scan found open. */
  open_ports: number[];
  /** The ports shown on its card: the open ones and the ones a project
   *  device holds, each with the name beside it, decided by the server. */
  ports: DiscoveredPort[];
  banners: Record<number, string>;
  protocols: string[];
  category: string | null;
  alive: boolean;
  identification: IdentificationMatch | null;
  evidence_log: DiscoveryEvidence[];
  mdns_services: string[];
  ssdp_info: Record<string, unknown> | null;
  snmp_info: Record<string, unknown> | null;
  /** What each port received from the scan's TCP probes, by port number. */
  port_probes?: Record<string, PortProbeRecord>;
}

/** One of a found device's ports: the name shown beside it (null when
 *  nothing names it) and the project device that holds it (null when none
 *  does; the scan never connects to a held port). */
export interface DiscoveredPort {
  port: number;
  label: string | null;
  in_use_by: string | null;
}

/** How one TCP probe reached its port: read the port's greeting with no
 *  connection of its own, connected (and sent its bytes, if it has any), not
 *  sent because the port asked for a login or is in use by a project device,
 *  or a driver's discovery companion held the port. */
export type PortProbeHow = "greeting" | "connected" | "login_prompt" | "in_use" | "companion";

export interface PortProbeCheck {
  probe_id: string;
  driver_id: string;
  how: PortProbeHow;
  matched?: boolean;
}

export interface PortProbeRecord {
  /** The project device connected to this port; the scan never opened it. */
  in_use_by?: string;
  /** What the port said when connected to. */
  greeting?: "login_prompt" | "spoke" | "silent";
  probes?: PortProbeCheck[];
}

export interface DiscoveryScanResult {
  scan_id: string;
  status: string;
  devices: DiscoveredDevice[];
  total_hosts_scanned: number;
  total_alive: number;
  total_devices: number;
  scan_duration_seconds: number;
  /** Environment problems that kept scan phases from working */
  warnings?: string[];
}

export interface DiscoveryScanStatus {
  scan_id: string;
  status: string;
  phase: string;
  phase_number: number;
  total_phases: number;
  message: string;
  progress: number;
  devices_found: number;
  started_at: number;
  duration: number;
  subnets: string[];
  total_hosts_scanned: number;
  /** Environment problems that kept scan phases from working */
  warnings: string[];
  /** Ceiling on the whole scan: the request's timeout, or the depth policy's. */
  budget_seconds: number;
  /** Deadline granted to each budgeted phase, derived from its workload. */
  phase_budgets: Record<string, number>;
}

export type ScanDepth = "quick" | "standard" | "thorough";

export interface DiscoveryConfig {
  snmp_enabled: boolean;
  // Whether a community string is configured. The value itself is a
  // credential and is never returned by the config endpoint.
  snmp_community_set: boolean;
  gentle_mode: boolean;
  scan_depth: ScanDepth;
  max_subnet_size: number;
  /**
   * Ceiling in seconds per depth. A scan normally finishes well inside these
   * — every phase is budgeted from its own workload and this is only the
   * backstop — so present it as an upper bound, not an estimate.
   */
  depth_budgets: Record<ScanDepth, number>;
}

export interface DiscoveryConfigUpdate {
  snmp_enabled: boolean;
  // Omit to keep the stored community string.
  snmp_community?: string;
  gentle_mode: boolean;
  scan_depth: ScanDepth;
  max_subnet_size: number;
}

export async function discoveryStartScan(options?: {
  subnets?: string[];
  extra_subnets?: string[];
  snmp_enabled?: boolean;
  snmp_community?: string;
  gentle_mode?: boolean;
  scan_depth?: ScanDepth;
  max_subnet_size?: number;
  timeout?: number;
  ignore_control_interface?: boolean;
}): Promise<{ scan_id: string; status: string; subnets: string[]; budget_seconds: number }> {
  return request("/discovery/scan", {
    method: "POST",
    body: JSON.stringify(options ?? {}),
  });
}

export async function discoveryGetStatus(): Promise<DiscoveryScanStatus> {
  return request("/discovery/status");
}

export async function discoveryGetResults(params?: {
  state?: DeviceState;
  category?: string;
  sort?: string;
}): Promise<DiscoveryScanResult> {
  const qs = new URLSearchParams();
  if (params?.state) qs.set("state", params.state);
  if (params?.category) qs.set("category", params.category);
  if (params?.sort) qs.set("sort", params.sort);
  const q = qs.toString();
  return request(`/discovery/results${q ? `?${q}` : ""}`);
}

export async function discoveryStopScan(): Promise<{ status: string }> {
  return request("/discovery/stop", { method: "POST" });
}

export async function discoveryClearResults(): Promise<{ status: string }> {
  return request("/discovery/clear", { method: "POST" });
}

export async function discoveryGetSubnets(): Promise<{ subnets: string[] }> {
  return request("/discovery/subnets");
}

export async function discoveryGetConfig(): Promise<DiscoveryConfig> {
  return request("/discovery/config");
}

export async function discoveryUpdateConfig(config: DiscoveryConfigUpdate): Promise<{ status: string }> {
  return request("/discovery/config", {
    method: "PUT",
    body: JSON.stringify(config),
  });
}

export async function discoveryAddDevice(options: {
  ip: string;
  driver_id: string;
  name?: string;
  config?: Record<string, unknown>;
  // No per-device `group`: device grouping lives in project-level
  // `device_groups` (v0.4.0+). The backend rejects unknown fields.
}): Promise<{ status: string; device_id: string; name: string }> {
  return request("/discovery/add-device", {
    method: "POST",
    body: JSON.stringify(options),
  });
}

export async function discoveryExport(): Promise<string> {
  const res = await fetch(`${BASE}/discovery/export`, {
    headers: { "Content-Type": "application/json" },
  });
  if (!res.ok) throw new Error(`Export failed: ${res.status}`);
  return res.text();
}

/** Add a scanned device with the driver its card chose, installing the driver
 *  first when it is not installed. The server installs the copy its own
 *  driver library lists, and refuses a driver it has no copy of. */
export async function discoveryInstallAndMatch(options: {
  ip: string;
  driver_id: string;
}): Promise<{
  status: string;
  device: DiscoveredDevice | null;
  device_id?: string;
  name?: string;
  error?: string;
  /** Required settings the scan cannot supply; set with "installed_not_added". */
  missing?: string[];
}> {
  return request("/discovery/install-and-match", {
    method: "POST",
    body: JSON.stringify(options),
  });
}
