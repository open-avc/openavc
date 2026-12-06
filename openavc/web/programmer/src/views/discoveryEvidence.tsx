import type { DiscoveryEvidence, PortProbeRecord } from "../api/discoveryClient";

// --- Evidence list ("Why?" reveal) ---
//
// Shared by the Discovery results and the device audit. Each record arrives
// with its line, `text`, worded by the server (audit/signal_text.py), the
// same line the device audit report prints, so it is drawn as it comes and
// never worded here. Beside it goes the detail the record's data holds (an
// mDNS instance and TXT excerpt, the SSDP fields, who answered a UDP probe,
// the SNMP description, a manufacturer's name as the device wrote it),
// dispatched on `data.kind`, whose values are stable per the API contract.

type EvidenceData = Record<string, unknown>;

/** A field's value when it is a non-empty string. */
function words(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

/** The first four TXT fields, each cut to 60 characters; null when none. */
function txtExcerpt(txt: unknown): string | null {
  if (!txt || typeof txt !== "object") return null;
  const entries = Object.entries(txt as EvidenceData).slice(0, 4);
  if (entries.length === 0) return null;
  return entries
    .map(([k, v]) => `${k}=${typeof v === "string" ? v.slice(0, 60) : JSON.stringify(v).slice(0, 60)}`)
    .join(", ");
}

const SSDP_FIELDS: [string, string][] = [
  ["manufacturer", "manufacturer"], ["model", "model"], ["friendly_name", "name"], ["server", "server"],
];

function mdnsDetail(data: EvidenceData): (string | null)[] {
  const instance = words(data.instance);
  const txt = txtExcerpt(data.txt);
  return [instance && `instance ${instance}`, txt && `TXT ${txt}`];
}

function ssdpDetail(data: EvidenceData): (string | null)[] {
  return SSDP_FIELDS.map(([field, name]) => {
    const value = words(data[field]);
    return value && `${name}: ${value}`;
  });
}

function broadcastDetail(data: EvidenceData): (string | null)[] {
  const response = data.response && typeof data.response === "object" ? (data.response as EvidenceData) : {};
  const ip = words(response.ip);
  return [ip && `response from ${ip}`, txtExcerpt(data.txt)];
}

/** The manufacturer as the device wrote it, when that differs from the alias
 *  the line names. */
function vendorDetail(data: EvidenceData): (string | null)[] {
  const raw = typeof data.raw === "string" ? data.raw : null;
  return [raw !== null && raw.toLowerCase() !== words(data.value) ? `"${raw}"` : null];
}

const DETAIL_BY_KIND = new Map<string, (data: EvidenceData) => (string | null)[]>([
  ["mdns", mdnsDetail],
  ["ssdp", ssdpDetail],
  ["broadcast", broadcastDetail],
  ["snmp_pen", (data) => [words(data.sysdescr)]],
  ["vendor_string", vendorDetail],
]);

/** The detail drawn beside a record's line, or null when it has none. */
export function evidenceDetail(ev: DiscoveryEvidence): string | null {
  const data = ev.data as EvidenceData;
  const say = typeof data.kind === "string" ? DETAIL_BY_KIND.get(data.kind) : undefined;
  const parts = (say ? say(data) : []).filter((p): p is string => Boolean(p));
  return parts.length > 0 ? parts.join("; ") : null;
}

/**
 * The evidence, one line each. ``pointsAt`` (the device audit's) names the
 * drivers each signal points at, or returns null to say nothing for it.
 */
export function EvidenceList({
  evidence,
  pointsAt,
}: {
  evidence: DiscoveryEvidence[];
  pointsAt?: (ev: DiscoveryEvidence) => string[] | null;
}) {
  if (evidence.length === 0) {
    return (
      <div style={{ marginTop: 4, fontSize: "var(--font-size-xs)", color: "var(--text-muted)" }}>
        No signals found.
      </div>
    );
  }
  return (
    <div style={{
      marginTop: 4, padding: "var(--space-sm)",
      background: "var(--bg-input)", borderRadius: "var(--radius)",
      fontSize: "var(--font-size-xs)", color: "var(--text-muted)",
    }}>
      {evidence.map((e, i) => {
        const detail = evidenceDetail(e);
        const drivers = pointsAt ? pointsAt(e) : null;
        return (
          <div key={i} style={{ marginBottom: 4 }}>
            <span style={{ color: "var(--text)" }}>{e.text}</span>
            {detail && (
              <span style={{ marginLeft: 8, fontStyle: "italic" }}>{detail}</span>
            )}
            {drivers && (
              <div style={{ paddingLeft: "var(--space-md)", overflowWrap: "anywhere" }}>
                {drivers.length === 0
                  ? "No driver uses this signal."
                  : `Points at ${drivers.length === 1 ? "" : `${drivers.length} drivers: `}${drivers.join(", ")}`}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// --- What each port received ---

function probeCount(n: number): string {
  return n === 1 ? "1 probe" : `${n} probes`;
}

/** One line per port for a discovered device's ``port_probes``: whether the
 *  port was in use by a project device or asked for a login, and how many TCP
 *  probes read its greeting, were sent, or were not sent. ``title`` names the
 *  drivers behind each count. */
export function portProbeLines(
  record: Record<string, PortProbeRecord> | undefined,
  driverName?: (id: string) => string | undefined,
): { port: string; text: string; title: string }[] {
  if (!record) return [];
  const name = (id: string) => driverName?.(id) ?? id;
  return Object.entries(record)
    .sort(([a], [b]) => Number(a) - Number(b))
    .map(([port, entry]) => {
      const probes = entry.probes ?? [];
      const by = (how: string) => probes.filter((p) => p.how === how);
      const read = by("greeting");
      const sent = [...by("connected"), ...by("companion")];
      const held = by("login_prompt");
      const parts: string[] = [];
      if (read.length) parts.push(`${probeCount(read.length)} read its greeting`);
      if (sent.length) parts.push(`${probeCount(sent.length)} connected`);
      if (held.length) parts.push(`${probeCount(held.length)} not sent`);
      let text: string;
      if (entry.in_use_by) {
        text = `Port ${port}: in use by ${entry.in_use_by}, so the scan did not connect to it.`;
      } else if (entry.greeting === "login_prompt") {
        text = `Port ${port}: asked for a login.${parts.length ? ` ${capitalize(parts.join(", "))}.` : ""}`;
      } else {
        text = `Port ${port}: ${parts.join(", ") || "no probes"}.`;
      }
      const names = (list: typeof probes) => list.map((p) => name(p.driver_id)).join(", ");
      const title = [
        read.length ? `Read its greeting: ${names(read)}` : "",
        sent.length ? `Connected: ${names(sent)}` : "",
        held.length ? `Not sent: ${names(held)}` : "",
      ].filter(Boolean).join("\n");
      return { port, text, title };
    });
}

function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
