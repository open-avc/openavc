/**
 * How each service beside the project is, as a person reads it: THE reader of
 * the records the server publishes as `system.service.<name>.state`, `.reason`
 * and `.since` (core/runtime_services.py), which the cloud heartbeat sends up
 * as its `services`.
 *
 * The server decides each state and writes each reason for an integrator.
 * This file holds what a surface adds: the name a person knows each service
 * by (the words of the setting that switches it on, where there is one), the
 * word for each state, its tone, and which records make a line (every one
 * that is not off, and an off one that says why, in the server's order: the
 * server gives an off service a reason only when it is asked for and cannot
 * run, such as Inter-System on a project whose system has it switched off).
 * The Dashboard reads it, and the
 * cloud service's system page runs this file as it stands to draw the same
 * lines from the last heartbeat, so it imports nothing.
 *
 * tests/test_ide_service_records_mirror.py holds the names and states here to
 * the server's.
 */

/** The services, in the server's order. */
export const SERVICE_NAMES = [
  "isc",
  "mdns_announcement",
  "cloud_agent",
  "cloud_certificate",
  "update_checks",
  "panel_software",
] as const;

export type ServiceName = (typeof SERVICE_NAMES)[number];

/** Every state a record can hold. */
export const SERVICE_STATES = [
  "running",
  "retrying",
  "given_up",
  "failed_to_start",
  "off",
] as const;

export type ServiceState = (typeof SERVICE_STATES)[number];

/** What a person calls each service. */
export const SERVICE_LABEL: Record<ServiceName, string> = {
  isc: "Inter-System",
  mdns_announcement: "Advertise on the network",
  cloud_agent: "Cloud connection",
  cloud_certificate: "Trusted certificate",
  update_checks: "Check for updates",
  panel_software: "Panel software updates",
};

/** The word shown for each state. */
export const SERVICE_STATE_WORD: Record<ServiceState, string> = {
  running: "Running",
  retrying: "Retrying",
  given_up: "Stopped trying",
  failed_to_start: "Did not start",
  off: "Off",
};

/** How each state is drawn: working, trying again by itself, needing a
 *  person, or switched off. Each surface picks its own colours. */
export type ServiceTone = "ok" | "attention" | "fault" | "off";

export const SERVICE_TONE: Record<ServiceState, ServiceTone> = {
  running: "ok",
  retrying: "attention",
  given_up: "fault",
  failed_to_start: "fault",
  off: "off",
};

/** One service's record as the server or the heartbeat gives it. */
export interface ServiceRecord {
  name: string;
  state: string;
  reason?: string | null;
  since?: string | null;
}

/** One service's line, ready to draw. */
export interface ServiceLine {
  name: ServiceName;
  label: string;
  state: ServiceState;
  word: string;
  tone: ServiceTone;
  /** Why it is not running; empty while it runs. */
  reason: string;
  /** When its state last changed (ISO 8601), or empty. */
  since: string;
}

const NAMES: ReadonlySet<string> = new Set(SERVICE_NAMES);
const STATES: ReadonlySet<string> = new Set(SERVICE_STATES);

/** A record's line, whatever its state; null for a name or state this file
 *  does not know. */
export function serviceLine(record: ServiceRecord): ServiceLine | null {
  if (!NAMES.has(record.name) || !STATES.has(record.state)) return null;
  const name = record.name as ServiceName;
  const state = record.state as ServiceState;
  return {
    name,
    label: SERVICE_LABEL[name],
    state,
    word: SERVICE_STATE_WORD[state],
    tone: SERVICE_TONE[state],
    reason: state === "running" ? "" : String(record.reason ?? ""),
    since: String(record.since ?? ""),
  };
}

/** A line worth drawing: the service is switched on, or it is off and says why. */
function isShown(line: ServiceLine | null): line is ServiceLine {
  return line !== null && (line.state !== "off" || line.reason !== "");
}

/** A line for each service that is switched on, or off with a reason, in the
 *  server's order: an off one with no reason, and a name or state this file
 *  does not know, make none. */
export function serviceLines(records: readonly ServiceRecord[]): ServiceLine[] {
  const byName = new Map<string, ServiceLine>();
  for (const line of records.map(serviceLine)) {
    if (isShown(line) && !byName.has(line.name)) byName.set(line.name, line);
  }
  return SERVICE_NAMES.flatMap((name) => byName.get(name) ?? []);
}

/** Each service's record out of the flat live-state map; a service with no
 *  state written yet has none. */
export function serviceRecordsIn(liveState: Record<string, unknown>): ServiceRecord[] {
  return SERVICE_NAMES.flatMap((name) => {
    const prefix = `system.service.${name}`;
    const state = liveState[`${prefix}.state`];
    if (typeof state !== "string") return [];
    return [{
      name,
      state,
      reason: String(liveState[`${prefix}.reason`] ?? ""),
      since: String(liveState[`${prefix}.since`] ?? ""),
    }];
  });
}
