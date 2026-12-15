import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
// The discovery tables are the driver contract's (types.gen.ts, from
// drivers/spec.py), the ones the server's discovery reader reads.
import {
  DISALLOWED_OPEN_PORTS,
  DISCOVERY_BLOCK_KEYS,
  FOLLOW_UP_STEP_TEMPLATE,
  MAX_PROBE_TIMEOUT_MS,
  TCP_PROBE_TIMEOUT_MS,
  TLS_ONLY_PROBE_KEYS,
  UDP_PROBE_TIMEOUT_MS,
  type DriverDefinition,
  type DriverDiscoveryAmxDdpFingerprint,
  type DriverDiscoveryConfig,
  type DriverDiscoveryExtractRule,
  type DriverDiscoveryMdnsFingerprint,
  type DriverDiscoveryProbe,
  type DriverDiscoveryPython,
  type DriverDiscoverySsdpFingerprint,
  type DriverDiscoveryWsDiscoveryFingerprint,
} from "../../api/types";
import { valuesAsText } from "./fieldText";

/** A fingerprint field as the platform reads it: one entry written on its
 *  own is a list of one. */
function asList<T>(value: T | T[] | undefined): T[] {
  if (value === undefined) return [];
  return Array.isArray(value) ? value : [value];
}

// Style tokens.
const SECTION: React.CSSProperties = {
  marginBottom: "var(--space-lg)",
  paddingBottom: "var(--space-md)",
  borderBottom: "1px solid var(--border-color)",
};
const H2: React.CSSProperties = {
  fontSize: "var(--font-size-md)",
  fontWeight: 700,
  marginBottom: "var(--space-xs)",
};
const INTRO: React.CSSProperties = {
  fontSize: "var(--font-size-sm)",
  color: "var(--text-muted)",
  marginBottom: "var(--space-md)",
};
const LABEL: React.CSSProperties = {
  display: "block",
  fontSize: "var(--font-size-sm)",
  fontWeight: 600,
  color: "var(--text-secondary)",
  marginTop: "var(--space-md)",
  marginBottom: "var(--space-xs)",
};
const HELP: React.CSSProperties = {
  fontSize: 11,
  color: "var(--text-muted)",
  marginTop: "var(--space-xs)",
};
const ROW: React.CSSProperties = {
  display: "flex",
  gap: "var(--space-xs)",
  alignItems: "center",
  marginBottom: "var(--space-xs)",
};
const CARD: React.CSSProperties = {
  padding: "var(--space-sm)",
  border: "1px solid var(--border-color)",
  borderRadius: "var(--radius)",
  marginBottom: "var(--space-sm)",
  display: "flex",
  flexDirection: "column",
  gap: "var(--space-xs)",
};
const ADD: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "var(--space-xs)",
  fontSize: "var(--font-size-sm)",
  color: "var(--accent)",
  padding: "var(--space-xs) 0",
};
const MONO: React.CSSProperties = {
  flex: 1,
  fontFamily: "var(--font-mono)",
  fontSize: "var(--font-size-sm)",
};
const FIELD_W: React.CSSProperties = { width: 110 };

// ---------------------------------------------------------------------------
// Sugar — collapse fingerprint records to bare strings when only the
// required field is set, so YAML output stays minimal.
// ---------------------------------------------------------------------------

const readMdns = (raw: string | DriverDiscoveryMdnsFingerprint) =>
  typeof raw === "string" ? { service: raw } : raw;

const writeMdns = (
  fp: DriverDiscoveryMdnsFingerprint,
): string | DriverDiscoveryMdnsFingerprint => {
  const txt = fp.txt && Object.keys(fp.txt).length > 0 ? fp.txt : undefined;
  if (!txt && !fp.cross_vendor) return fp.service;
  return {
    service: fp.service,
    ...(txt && { txt }),
    ...(fp.cross_vendor && { cross_vendor: true as const }),
  };
};

const readSsdp = (raw: string | DriverDiscoverySsdpFingerprint) =>
  typeof raw === "string" ? { device_type: raw } : raw;

const writeSsdp = (fp: DriverDiscoverySsdpFingerprint) =>
  fp.cross_vendor || fp.model || fp.manufacturer || fp.friendly_name
    ? fp
    : fp.device_type;

const readPython = (raw: string | DriverDiscoveryPython) =>
  typeof raw === "string" ? { file: raw } : raw;

const writePython = (fp: DriverDiscoveryPython) =>
  fp.cross_vendor ? fp : fp.file;

// ---------------------------------------------------------------------------
// Top-level
// ---------------------------------------------------------------------------

// The fingerprints an edit writes as a list (one written on its own is a list
// of one to the platform).
const LISTED_FINGERPRINTS: ReadonlySet<string> = new Set([
  "mdns",
  "ssdp",
  "amx_ddp",
  "ws_discovery",
]);

/** What an edit keeps of one key's value: a key left empty (unset, an empty
 *  string or list) is left out, so the written YAML stays clean. */
function keptValue(key: string, value: unknown): unknown {
  if (value === undefined || value === null || value === "") return undefined;
  if (LISTED_FINGERPRINTS.has(key)) {
    const list = asList(value);
    return list.length ? list : undefined;
  }
  if (Array.isArray(value) && value.length === 0) return undefined;
  return value;
}

/** The block an edit writes: the contract's keys in its order, then any key
 *  the tab does not show, kept as written (the server's check names a key
 *  the platform does not read; an edit elsewhere never drops it). */
function writtenBlock(next: DriverDiscoveryConfig): DriverDiscoveryConfig | undefined {
  const fields = next as Record<string, unknown>;
  const contract: readonly string[] = DISCOVERY_BLOCK_KEYS;
  const others = Object.keys(fields).filter((key) => !contract.includes(key));
  const block: Record<string, unknown> = {};
  for (const key of [...contract, ...others]) {
    const value = keptValue(key, fields[key]);
    if (value !== undefined) block[key] = value;
  }
  return Object.keys(block).length > 0 ? block : undefined;
}

interface DiscoveryHintsEditorProps {
  draft: DriverDefinition;
  onUpdate: (partial: Partial<DriverDefinition>) => void;
}

export function DiscoveryHintsEditor({
  draft,
  onUpdate,
}: DiscoveryHintsEditorProps) {
  const cfg: DriverDiscoveryConfig = draft.discovery ?? {};

  const update = (next: DriverDiscoveryConfig) =>
    onUpdate({ discovery: writtenBlock(next) });

  return (
    <div>
      {/* Read-only: written by the driver's author (or the catalog build, in
          its index) when a fingerprint needs a newer discovery reader than
          the driver's floor; older platforms skip the block. */}
      {cfg.requires && (
        <div
          style={{
            fontSize: "var(--font-size-sm)",
            color: "var(--text-muted)",
            marginBottom: "var(--space-md)",
          }}
        >
          Discovery requires platform {cfg.requires}. An older OpenAVC runs
          this driver without its discovery hints.
        </div>
      )}
      <FingerprintsSection cfg={cfg} update={update} />
      <HintsSection cfg={cfg} update={update} />
      <AdvancedSection />
      <HelpSection />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Fingerprints
// ---------------------------------------------------------------------------

function FingerprintsSection({
  cfg,
  update,
}: {
  cfg: DriverDiscoveryConfig;
  update: (next: DriverDiscoveryConfig) => void;
}) {
  return (
    <div style={SECTION}>
      <div style={H2}>Fingerprints</div>
      <div style={INTRO}>
        A fingerprint identifies the device on its own: one match is
        enough for the platform to claim the device for this driver.
        Add any combination below.
      </div>

      <MdnsList
        items={asList(cfg.mdns).map(readMdns)}
        onChange={(next) => update({ ...cfg, mdns: next.map(writeMdns) })}
      />
      <SsdpList
        items={asList(cfg.ssdp).map(readSsdp)}
        onChange={(next) => update({ ...cfg, ssdp: next.map(writeSsdp) })}
      />
      <AmxDdpList
        items={asList(cfg.amx_ddp)}
        onChange={(next) => update({ ...cfg, amx_ddp: next })}
      />
      <WsDiscoveryList
        items={asList(cfg.ws_discovery)}
        onChange={(next) => update({ ...cfg, ws_discovery: next })}
      />
      <ProbeBlock
        kind="tcp"
        probe={cfg.tcp_probe}
        onChange={(p) => update({ ...cfg, tcp_probe: p })}
      />
      <ProbeBlock
        kind="udp"
        probe={cfg.udp_probe}
        onChange={(p) => update({ ...cfg, udp_probe: p })}
      />
      <PythonBlock
        python={cfg.python ? readPython(cfg.python) : undefined}
        onChange={(p) =>
          update({ ...cfg, python: p ? writePython(p) : undefined })
        }
      />
    </div>
  );
}

function MdnsList({
  items,
  onChange,
}: {
  items: DriverDiscoveryMdnsFingerprint[];
  onChange: (next: DriverDiscoveryMdnsFingerprint[]) => void;
}) {
  const setAt = (
    i: number,
    patch: Partial<DriverDiscoveryMdnsFingerprint>,
  ) => {
    const next = [...items];
    next[i] = { ...next[i], ...patch };
    onChange(next);
  };
  const remove = (i: number) => onChange(items.filter((_, j) => j !== i));
  return (
    <div>
      <label style={LABEL}>mDNS announcement</label>
      {items.map((item, i) => (
        <div key={i} style={CARD}>
          <div style={ROW}>
            <input
              type="text"
              value={item.service}
              placeholder="_pjlink._tcp.local."
              onChange={(e) => setAt(i, { service: e.target.value })}
              style={MONO}
            />
            <CrossVendorToggle
              checked={!!item.cross_vendor}
              onChange={(v) => setAt(i, { cross_vendor: v || undefined })}
            />
            <RemoveButton onClick={() => remove(i)} />
          </div>
          <TxtFilterEditor
            txt={item.txt === undefined ? undefined : valuesAsText(item.txt)}
            onChange={(txt) => setAt(i, { txt })}
          />
        </div>
      ))}
      <button
        type="button"
        onClick={() => onChange([...items, { service: "" }])}
        style={ADD}
      >
        <Plus size={12} /> Add mDNS service
      </button>
      <div style={HELP}>
        Add a TXT-record filter when the service type is generic (
        <code>_http._tcp.local.</code>) so two drivers don't collide.
      </div>
    </div>
  );
}

function SsdpList({
  items,
  onChange,
}: {
  items: DriverDiscoverySsdpFingerprint[];
  onChange: (next: DriverDiscoverySsdpFingerprint[]) => void;
}) {
  const setAt = (
    i: number,
    patch: Partial<DriverDiscoverySsdpFingerprint>,
  ) => {
    const next = [...items];
    next[i] = { ...next[i], ...patch };
    onChange(next);
  };
  return (
    <div>
      <label style={LABEL}>SSDP / UPnP device type</label>
      {items.map((item, i) => (
        <div key={i} style={CARD}>
          <div style={ROW}>
            <input
              type="text"
              value={item.device_type}
              placeholder="urn:schemas-upnp-org:device:MediaRenderer:1"
              onChange={(e) => setAt(i, { device_type: e.target.value })}
              style={MONO}
            />
            <CrossVendorToggle
              checked={!!item.cross_vendor}
              onChange={(v) => setAt(i, { cross_vendor: v || undefined })}
            />
            <RemoveButton
              onClick={() => onChange(items.filter((_, j) => j !== i))}
            />
          </div>
          <div style={ROW}>
            <input
              type="text"
              value={item.model ?? ""}
              placeholder="Model filter (exact, e.g. ATDM-0604a)"
              onChange={(e) => setAt(i, { model: e.target.value || undefined })}
              style={MONO}
            />
            <input
              type="text"
              value={item.manufacturer ?? ""}
              placeholder="Manufacturer filter"
              onChange={(e) =>
                setAt(i, { manufacturer: e.target.value || undefined })
              }
              style={MONO}
            />
            <input
              type="text"
              value={item.friendly_name ?? ""}
              placeholder="Friendly-name filter"
              onChange={(e) =>
                setAt(i, { friendly_name: e.target.value || undefined })
              }
              style={MONO}
            />
          </div>
        </div>
      ))}
      <button
        type="button"
        onClick={() => onChange([...items, { device_type: "" }])}
        style={ADD}
      >
        <Plus size={12} /> Add SSDP type
      </button>
      <div style={HELP}>
        Add a model / manufacturer filter when several devices share one
        device-type URN (common for a vendor&apos;s whole product family).
        The filter matches the device&apos;s UPnP description exactly,
        case-insensitive.
      </div>
    </div>
  );
}

function AmxDdpList({
  items,
  onChange,
}: {
  items: DriverDiscoveryAmxDdpFingerprint[];
  onChange: (next: DriverDiscoveryAmxDdpFingerprint[]) => void;
}) {
  const setAt = (
    i: number,
    patch: Partial<DriverDiscoveryAmxDdpFingerprint>,
  ) => {
    const next = [...items];
    next[i] = { ...next[i], ...patch };
    onChange(next);
  };
  return (
    <div>
      <label style={LABEL}>AMX device beacon</label>
      {items.map((item, i) => (
        <div key={i} style={ROW}>
          <input
            type="text"
            placeholder="Make (e.g. Polycom)"
            value={item.make}
            onChange={(e) => setAt(i, { make: e.target.value })}
            style={{ flex: 1 }}
          />
          <input
            type="text"
            placeholder="Model pattern (e.g. SoundStructure*)"
            value={item.model_pattern ?? ""}
            onChange={(e) =>
              setAt(i, { model_pattern: e.target.value || undefined })
            }
            style={{ flex: 1 }}
          />
          <CrossVendorToggle
            checked={!!item.cross_vendor}
            onChange={(v) => setAt(i, { cross_vendor: v || undefined })}
          />
          <RemoveButton
            onClick={() => onChange(items.filter((_, j) => j !== i))}
          />
        </div>
      ))}
      <button
        type="button"
        onClick={() => onChange([...items, { make: "" }])}
        style={ADD}
      >
        <Plus size={12} /> Add AMX beacon
      </button>
      <div style={HELP}>
        AMX devices broadcast a UDP beacon on port 9131. Match on
        manufacturer name and (optionally) a model glob.
      </div>
    </div>
  );
}

// What a new WS-Discovery row starts as: the type nearly every IP camera and
// encoder answers for, which the author can change.
const NEW_WS_DISCOVERY_TYPE: DriverDiscoveryWsDiscoveryFingerprint = {
  type: "NetworkVideoTransmitter",
  namespace: "http://www.onvif.org/ver10/network/wsdl",
};

function WsDiscoveryList({
  items,
  onChange,
}: {
  items: DriverDiscoveryWsDiscoveryFingerprint[];
  onChange: (next: DriverDiscoveryWsDiscoveryFingerprint[]) => void;
}) {
  const setAt = (
    i: number,
    patch: Partial<DriverDiscoveryWsDiscoveryFingerprint>,
  ) => {
    const next = [...items];
    next[i] = { ...next[i], ...patch };
    onChange(next);
  };
  return (
    <div>
      <label style={LABEL}>WS-Discovery type</label>
      {items.map((item, i) => (
        <div key={i} style={CARD}>
          <div style={ROW}>
            <input
              type="text"
              aria-label="WS-Discovery type"
              value={item.type}
              placeholder="Type (e.g. NetworkVideoTransmitter)"
              onChange={(e) => setAt(i, { type: e.target.value })}
              style={MONO}
            />
            <input
              type="text"
              aria-label="WS-Discovery namespace"
              value={item.namespace}
              placeholder="Namespace (e.g. http://www.onvif.org/ver10/network/wsdl)"
              onChange={(e) => setAt(i, { namespace: e.target.value })}
              style={MONO}
            />
            <CrossVendorToggle
              checked={!!item.cross_vendor}
              onChange={(v) => setAt(i, { cross_vendor: v || undefined })}
            />
            <RemoveButton
              onClick={() => onChange(items.filter((_, j) => j !== i))}
            />
          </div>
          <div style={ROW}>
            <input
              type="text"
              value={item.hardware ?? ""}
              placeholder="Hardware filter (exact, e.g. P3265-V)"
              onChange={(e) =>
                setAt(i, { hardware: e.target.value || undefined })
              }
              style={MONO}
            />
            <input
              type="text"
              value={item.manufacturer ?? ""}
              placeholder="Manufacturer filter"
              onChange={(e) =>
                setAt(i, { manufacturer: e.target.value || undefined })
              }
              style={MONO}
            />
            <input
              type="text"
              value={item.name ?? ""}
              placeholder="Name filter"
              onChange={(e) => setAt(i, { name: e.target.value || undefined })}
              style={MONO}
            />
          </div>
        </div>
      ))}
      <button
        type="button"
        onClick={() => onChange([...items, { ...NEW_WS_DISCOVERY_TYPE }])}
        style={ADD}
      >
        <Plus size={12} /> Add WS-Discovery type
      </button>
      <div style={HELP}>
        IP cameras and video encoders answer a WS-Discovery question on UDP
        port 3702 with the types they offer. Write the type&apos;s name without
        a prefix, and its namespace. The filters match the device&apos;s
        hardware, manufacturer and name exactly, case-insensitive.
      </div>
    </div>
  );
}

function ProbeBlock({
  kind,
  probe,
  onChange,
}: {
  kind: "tcp" | "udp";
  probe?: DriverDiscoveryProbe;
  onChange: (probe: DriverDiscoveryProbe | undefined) => void;
}) {
  const labelText = kind === "tcp" ? "TCP probe" : "UDP probe";

  if (!probe) {
    return (
      <div>
        <label style={LABEL}>{labelText}</label>
        <button
          type="button"
          onClick={() =>
            onChange(
              kind === "tcp"
                ? { port: 5000 }
                : { port: 6000, send_ascii: "", expect: "" },
            )
          }
          style={ADD}
        >
          <Plus size={12} /> Add {labelText}
        </button>
        <div style={HELP}>
          {kind === "tcp"
            ? "Connect on a vendor port. Optionally send a query and match the response."
            : "Broadcast a query on a vendor port and match the reply."}
        </div>
      </div>
    );
  }

  // How long the probe waits when it writes no timeout_ms (the contract's).
  const defaultWait =
    kind === "tcp" ? TCP_PROBE_TIMEOUT_MS : UDP_PROBE_TIMEOUT_MS;

  // "send" mode: ascii / hex / none (none = TCP connect-only).
  const sendMode: "ascii" | "hex" | "none" =
    probe.send_hex !== undefined
      ? "hex"
      : probe.send_ascii !== undefined
        ? "ascii"
        : "none";

  const setSendMode = (next: "ascii" | "hex" | "none") => {
    const carry =
      probe.send_ascii !== undefined ? probe.send_ascii : probe.send_hex ?? "";
    const { send_ascii: _a, send_hex: _h, ...rest } = probe;
    if (next === "none") onChange(rest);
    else if (next === "ascii") onChange({ ...rest, send_ascii: carry });
    else onChange({ ...rest, send_hex: carry });
  };

  const setSend = (val: string) => {
    const { send_ascii: _a, send_hex: _h, ...rest } = probe;
    if (sendMode === "ascii") onChange({ ...rest, send_ascii: val });
    else if (sendMode === "hex") onChange({ ...rest, send_hex: val });
  };

  // The runtime accepts exactly one response matcher per probe (hints.py:
  // _parse_response_match rejects more than one). Model it as a single mode +
  // value rather than three independent inputs, mirroring the Send selector
  // above, so an author can never declare two.
  const expectMode: "none" | "expect" | "expect_regex" | "expect_hex" =
    probe.expect !== undefined
      ? "expect"
      : probe.expect_regex !== undefined
        ? "expect_regex"
        : probe.expect_hex !== undefined
          ? "expect_hex"
          : "none";

  const setExpectMode = (next: typeof expectMode) => {
    const carry = probe.expect ?? probe.expect_regex ?? probe.expect_hex ?? "";
    const { expect: _e, expect_regex: _r, expect_hex: _h, ...rest } = probe;
    if (next === "none") onChange(rest);
    else onChange({ ...rest, [next]: carry });
  };

  const setExpect = (val: string) => {
    if (expectMode === "none") return;
    const { expect: _e, expect_regex: _r, expect_hex: _h, ...rest } = probe;
    onChange({ ...rest, [expectMode]: val });
  };

  // A key only TLS reads (the contract's TLS_ONLY_PROBE_KEYS, cert_subject)
  // is refused on a probe without tls: true, so turning TLS off drops each.
  const setTls = (next: boolean) => {
    if (next) {
      onChange({ ...probe, tls: true });
      return;
    }
    const rest: DriverDiscoveryProbe = { ...probe };
    delete rest.tls;
    for (const key of TLS_ONLY_PROBE_KEYS) delete rest[key];
    onChange(rest);
  };

  // The follow-up step. It exists for a device whose parameter set is a strict
  // subset of a bigger sibling's: nothing it answers is unique to it, so the
  // only discriminator is a question the BIG one answers and this one ignores.
  const follow = probe.then;
  const followMode: "silence" | "expect" | "expect_regex" | "expect_hex" =
    !follow || follow.expect_silence
      ? "silence"
      : follow.expect_regex !== undefined
        ? "expect_regex"
        : follow.expect_hex !== undefined
          ? "expect_hex"
          : "expect";

  // A new step starts from the contract's template: no answer expected, a
  // short wait, and nothing to send yet (the server's check names that until
  // the author writes it).
  const setFollowEnabled = (next: boolean) => {
    if (next) {
      onChange({ ...probe, then: { ...FOLLOW_UP_STEP_TEMPLATE } });
      return;
    }
    const { then: _t, ...rest } = probe;
    onChange(rest);
  };

  const patchFollow = (patch: Record<string, unknown>) => {
    if (!follow) return;
    onChange({ ...probe, then: { ...follow, ...patch } });
  };

  // A step that writes no wait waits as long as its probe does.
  const setFollowWait = (text: string) => {
    if (!follow) return;
    const { timeout_ms: _w, ...rest } = follow;
    const wait = parseInt(text);
    onChange({ ...probe, then: wait ? { ...rest, timeout_ms: wait } : rest });
  };

  // An edit keeps the form the step sends in: text (send_ascii) stays text;
  // a new step sends bytes, as the box's example shows.
  const setFollowSend = (val: string) => {
    if (!follow) return;
    const { send_ascii: _a, send_hex: _h, ...rest } = follow;
    const form = follow.send_ascii !== undefined ? "send_ascii" : "send_hex";
    onChange({ ...probe, then: { ...rest, [form]: val } });
  };

  const setFollowMode = (mode: typeof followMode) => {
    if (!follow) return;
    const carry =
      follow.expect ?? follow.expect_regex ?? follow.expect_hex ?? "";
    const {
      expect_silence: _s,
      expect: _e,
      expect_regex: _r,
      expect_hex: _h,
      ...rest
    } = follow;
    // Silence and a matcher are mutually exclusive — the loader refuses a step
    // that declares both, so the editor cannot produce that combination.
    if (mode === "silence") {
      onChange({ ...probe, then: { ...rest, expect_silence: true } });
    } else {
      onChange({ ...probe, then: { ...rest, [mode]: carry } });
    }
  };

  const expectPlaceholder =
    expectMode === "expect_regex"
      ? "^NS-([A-Z0-9]+)"
      : expectMode === "expect_hex"
        ? "AA55"
        : "NovaStar";

  return (
    <div>
      <label style={LABEL}>{labelText}</label>
      <div style={CARD}>
        <div style={ROW}>
          <span style={FIELD_W}>Port</span>
          <input
            type="number"
            min={1}
            max={65535}
            value={probe.port || ""}
            onChange={(e) =>
              onChange({ ...probe, port: parseInt(e.target.value) || 0 })
            }
            style={{ width: 120 }}
          />
          <span style={{ flex: 1 }} />
          <CrossVendorToggle
            checked={!!probe.cross_vendor}
            onChange={(v) =>
              onChange({ ...probe, cross_vendor: v || undefined })
            }
          />
          <RemoveButton onClick={() => onChange(undefined)} />
        </div>

        <div style={ROW}>
          <span style={FIELD_W}>Send</span>
          <select
            value={sendMode}
            onChange={(e) =>
              setSendMode(e.target.value as "ascii" | "hex" | "none")
            }
          >
            {kind === "tcp" && <option value="none">connect-only</option>}
            <option value="ascii">ASCII</option>
            <option value="hex">Hex</option>
          </select>
          {sendMode !== "none" && (
            <input
              type="text"
              placeholder={sendMode === "hex" ? "00010203" : "QUERY\\r\\n"}
              value={
                sendMode === "hex"
                  ? probe.send_hex ?? ""
                  : probe.send_ascii ?? ""
              }
              onChange={(e) => setSend(e.target.value)}
              style={MONO}
            />
          )}
        </div>

        <div style={ROW}>
          <span style={FIELD_W}>Expect</span>
          <select
            value={expectMode}
            onChange={(e) => setExpectMode(e.target.value as typeof expectMode)}
          >
            <option value="none">none</option>
            <option value="expect">substring</option>
            <option value="expect_regex">regex</option>
            <option value="expect_hex">hex prefix</option>
          </select>
          {expectMode !== "none" && (
            <input
              type="text"
              placeholder={expectPlaceholder}
              value={probe[expectMode] ?? ""}
              onChange={(e) => setExpect(e.target.value)}
              style={MONO}
            />
          )}
        </div>
        <div style={HELP}>
          Pick exactly one matcher: substring, regex, or hex prefix.
          {kind === "udp" && " UDP probes need a matcher."}
          {kind === "tcp" &&
            sendMode !== "none" &&
            " TCP probes that send bytes also need a matcher."}
        </div>

        {kind === "udp" && (
          <>
            <div style={ROW}>
              <span style={FIELD_W}>Reply port</span>
              <input
                type="number"
                min={1}
                max={65535}
                placeholder="the sender's"
                value={probe.reply_port ?? ""}
                onChange={(e) =>
                  onChange({
                    ...probe,
                    reply_port: parseInt(e.target.value) || undefined,
                  })
                }
                style={{ width: 120 }}
              />
            </div>
            <div style={{ ...HELP, marginTop: 0 }}>
              Leave this blank unless the device answers by broadcasting to a
              fixed port instead of replying to the port the probe came from.
              The scan then listens on that port and keeps only answers from
              the networks it scanned.
            </div>
          </>
        )}

        {kind === "tcp" && (
          <>
            <div style={ROW}>
              <span style={FIELD_W}>TLS</span>
              <label
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                  fontSize: 11,
                  color: "var(--text-muted)",
                }}
              >
                <input
                  type="checkbox"
                  checked={!!probe.tls}
                  onChange={(e) => setTls(e.target.checked)}
                />
                wrap the connection in TLS
              </label>
            </div>
            {probe.tls && (
              <div style={ROW}>
                <span style={FIELD_W}>Cert subject</span>
                <input
                  type="text"
                  placeholder="CN=ACME-"
                  value={probe.cert_subject ?? ""}
                  onChange={(e) =>
                    onChange({
                      ...probe,
                      cert_subject: e.target.value || undefined,
                    })
                  }
                  style={MONO}
                />
              </div>
            )}
            <div style={{ ...HELP, marginTop: 0 }}>
              Turn TLS on for a device that only answers over HTTPS. With it
              on you can also match the name on the device's own certificate,
              a regex against the certificate subject, which identifies gear
              that says nothing useful on the wire. A probe with only a
              certificate subject and no send/expect matches on the
              certificate alone.
            </div>

            <div style={ROW}>
              <span style={FIELD_W}>Second question</span>
              <label
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 4,
                  fontSize: 11,
                  color: "var(--text-muted)",
                }}
              >
                <input
                  type="checkbox"
                  checked={!!follow}
                  onChange={(e) => setFollowEnabled(e.target.checked)}
                />
                ask something else on the same connection
              </label>
            </div>
            {follow && (
              <>
                <div style={ROW}>
                  <span style={FIELD_W}>Send</span>
                  <input
                    type="text"
                    placeholder="B0 63 00 B0 62 27 B0 60 7F"
                    value={follow.send_hex ?? follow.send_ascii ?? ""}
                    onChange={(e) => setFollowSend(e.target.value)}
                    style={MONO}
                  />
                </div>
                <div style={ROW}>
                  <span style={FIELD_W}>Expect</span>
                  <select
                    value={followMode}
                    onChange={(e) =>
                      setFollowMode(e.target.value as typeof followMode)
                    }
                  >
                    <option value="silence">no answer</option>
                    <option value="expect">substring</option>
                    <option value="expect_regex">regex</option>
                    <option value="expect_hex">hex prefix</option>
                  </select>
                  {followMode !== "silence" && (
                    <input
                      type="text"
                      value={follow[followMode] ?? ""}
                      onChange={(e) =>
                        patchFollow({ [followMode]: e.target.value })
                      }
                      style={MONO}
                    />
                  )}
                  <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    within
                  </span>
                  <input
                    type="number"
                    aria-label="Second question timeout (ms)"
                    min={1}
                    max={MAX_PROBE_TIMEOUT_MS}
                    placeholder={String(probe.timeout_ms ?? defaultWait)}
                    value={follow.timeout_ms ?? ""}
                    onChange={(e) => setFollowWait(e.target.value)}
                    style={{ width: 80 }}
                  />
                  <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    ms
                  </span>
                </div>
                <div style={{ ...HELP, marginTop: 0 }}>
                  Use this when your device shares a protocol with a bigger
                  model and answers nothing the bigger one doesn't. Ask for
                  something only the bigger model has and set Expect to
                  &ldquo;no answer&rdquo; &mdash; staying quiet is then what
                  identifies yours. Proving silence costs the whole timeout,
                  so keep it short.
                </div>
              </>
            )}
          </>
        )}

        <div style={ROW}>
          <span style={FIELD_W}>Manufacturer</span>
          <input
            type="text"
            placeholder="Acme"
            value={probe.extract_manufacturer ?? ""}
            onChange={(e) =>
              onChange({
                ...probe,
                extract_manufacturer: e.target.value || undefined,
              })
            }
            style={{ flex: 1 }}
          />
        </div>
        <div style={{ ...HELP, marginTop: 0 }}>
          Static manufacturer string the response confirms. It feeds the
          manufacturer-alias hint path so peer vendor drivers can claim
          the device.
        </div>

        <div style={ROW}>
          <span style={FIELD_W}>Timeout (ms)</span>
          <input
            type="number"
            aria-label="Probe timeout (ms)"
            min={1}
            max={MAX_PROBE_TIMEOUT_MS}
            placeholder={String(defaultWait)}
            value={probe.timeout_ms ?? ""}
            onChange={(e) =>
              onChange({
                ...probe,
                timeout_ms: parseInt(e.target.value) || undefined,
              })
            }
            style={{ width: 120 }}
          />
        </div>

        <label style={{ ...LABEL, marginTop: 0 }}>
          Extract metadata (optional)
        </label>
        <ExtractEditor
          rules={probe.extract ?? {}}
          onChange={(rules) =>
            onChange({
              ...probe,
              extract: Object.keys(rules).length > 0 ? rules : undefined,
            })
          }
        />
      </div>
    </div>
  );
}

function PythonBlock({
  python,
  onChange,
}: {
  python: DriverDiscoveryPython | undefined;
  onChange: (python: DriverDiscoveryPython | undefined) => void;
}) {
  if (!python) {
    return (
      <div>
        <label style={LABEL}>Python escape hatch</label>
        <button
          type="button"
          onClick={() => onChange({ file: "" })}
          style={ADD}
        >
          <Plus size={12} /> Add Python file
        </button>
        <div style={HELP}>
          Use when the wire format needs multi-step handshakes,
          encrypted payloads, or framing too dynamic for the
          declarative TCP/UDP probe blocks. Path is relative to the
          driver file. The module must export{" "}
          <code>async def probe(ctx) -&gt; None</code>.
        </div>
      </div>
    );
  }
  return (
    <div>
      <label style={LABEL}>Python escape hatch</label>
      <div style={ROW}>
        <input
          type="text"
          placeholder="./pjlink_class1_discovery.py"
          value={python.file}
          onChange={(e) => onChange({ ...python, file: e.target.value })}
          style={MONO}
        />
        <CrossVendorToggle
          checked={!!python.cross_vendor}
          onChange={(v) =>
            onChange({ ...python, cross_vendor: v || undefined })
          }
        />
        <RemoveButton onClick={() => onChange(undefined)} />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Hints
// ---------------------------------------------------------------------------

function HintsSection({
  cfg,
  update,
}: {
  cfg: DriverDiscoveryConfig;
  update: (next: DriverDiscoveryConfig) => void;
}) {
  return (
    <div style={SECTION}>
      <div style={H2}>Hints</div>
      <div style={INTRO}>
        Hints don't identify a device alone, but combining several
        narrows the candidates down to a "possible" match.
      </div>

      <label style={LABEL}>OUI prefixes (MAC vendor)</label>
      <StringList
        items={cfg.oui ?? []}
        onChange={(next) => update({ ...cfg, oui: next })}
        placeholder="00:0e:dd"
      />
      <div style={HELP}>
        The first three bytes of the MAC address. If the maker's only IEEE block is a
        smaller one, enter its 7 or 9 characters instead (18:66:96:1).
      </div>

      <label style={LABEL}>Hostname patterns (regex)</label>
      <StringList
        items={cfg.hostname ?? []}
        onChange={(next) => update({ ...cfg, hostname: next })}
        placeholder="^MXA"
      />

      <label style={LABEL}>Open ports</label>
      <PortList
        ports={cfg.port_open ?? []}
        onChange={(next) => update({ ...cfg, port_open: next })}
      />
      <div style={HELP}>
        Vendor-specific TCP/UDP ports the device exposes (e.g.{" "}
        <code>4352</code> for PJLink, <code>17567</code> for Lightware
        LW3). Common web/SSH and admin-UI ports (
        <code>{[...DISALLOWED_OPEN_PORTS].sort((a, b) => a - b).join(", ")}</code>)
        are rejected. They would match nearly every host on the LAN.
      </div>

      <label style={LABEL}>Manufacturer aliases</label>
      <StringList
        items={cfg.manufacturer_alias ?? []}
        onChange={(next) => update({ ...cfg, manufacturer_alias: next })}
        placeholder="Sharp NEC"
      />
      <div style={HELP}>
        Names the matcher should treat as belonging to this driver
        when another driver's probe response carries them
        (case-insensitive).
      </div>

      <label style={LABEL}>SNMP enterprise number</label>
      <input
        type="number"
        placeholder="17049"
        value={cfg.snmp_pen ?? ""}
        onChange={(e) => {
          const n = parseInt(e.target.value);
          update({ ...cfg, snmp_pen: !isNaN(n) && n > 0 ? n : undefined });
        }}
        style={{ width: 200 }}
      />
      <div style={HELP}>
        IANA Private Enterprise Number (e.g. 17049 for Extron).
        Surfaces when SNMP is enabled in the discovery scan.
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Advanced + Help
// ---------------------------------------------------------------------------

function AdvancedSection() {
  return (
    <div style={SECTION}>
      <div style={H2}>Advanced</div>
      <label style={LABEL}>Cross-vendor fingerprints</label>
      <div style={INTRO}>
        Toggle <strong>cross-vendor</strong> on a fingerprint when the
        same wire signal is emitted by more than one vendor's devices:
        PJLink projectors from any manufacturer, Crestron family
        devices on CIP, ONVIF-compliant cameras. When only cross-vendor
        fingerprints match, a peer driver that claims the same device
        through a manufacturer alias, OUI, or hostname hint is offered
        too. It comes first, with this driver as an <em>alternative</em>,
        when it has no fingerprint of its own and is for the kind of
        equipment the device reported; otherwise it follows this driver.
      </div>
      <label style={LABEL}>Manual-only devices</label>
      <div style={INTRO}>
        If your device has no network announcement and no useful hint
        (no distinctive OUI, hostname pattern, or open port), leave
        both <em>Fingerprints</em> and <em>Hints</em> empty.
        Integrators add it manually from the Add Device dialog;
        document the manual-add steps under Help → Setup on the
        General tab so they know what host / port to enter.
      </div>
    </div>
  );
}

function HelpSection() {
  return (
    <div>
      <div style={H2}>Help</div>
      <div style={INTRO}>
        A typical driver declares one fingerprint plus one or two
        hints:
      </div>
      <pre
        style={{
          background: "var(--bg-secondary)",
          border: "1px solid var(--border-color)",
          borderRadius: "var(--radius)",
          padding: "var(--space-sm)",
          fontSize: "var(--font-size-sm)",
          marginBottom: "var(--space-md)",
          whiteSpace: "pre-wrap",
        }}
      >
{`discovery:
  mdns: "_pjlink._tcp.local."
  oui:
    - "00:0e:dd"`}
      </pre>
      <div style={INTRO}>
        See the{" "}
        <a
          href="https://docs.openavc.com/creating-drivers/#discovery"
          target="_blank"
          rel="noreferrer"
        >
          Discovery section of creating-drivers
        </a>{" "}
        for the full schema reference.
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tiny shared bits
// ---------------------------------------------------------------------------

function CrossVendorToggle({
  checked,
  onChange,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <label
      title="Cross-vendor: signal shared by multiple manufacturers; a peer driver that a vendor-specific hint names is offered too, and may come first."
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 4,
        fontSize: 11,
        color: "var(--text-muted)",
      }}
    >
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      cross-vendor
    </label>
  );
}

function RemoveButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      style={{ padding: 2, color: "var(--text-muted)" }}
      title="Remove"
    >
      <Trash2 size={14} />
    </button>
  );
}

function StringList({
  items,
  onChange,
  placeholder,
}: {
  items: string[];
  onChange: (items: string[]) => void;
  placeholder?: string;
}) {
  return (
    <div>
      {items.map((item, i) => (
        <div key={i} style={ROW}>
          <input
            type="text"
            value={item}
            onChange={(e) => {
              const next = [...items];
              next[i] = e.target.value;
              onChange(next);
            }}
            placeholder={placeholder}
            style={MONO}
          />
          <RemoveButton
            onClick={() => onChange(items.filter((_, j) => j !== i))}
          />
        </div>
      ))}
      <button
        type="button"
        onClick={() => onChange([...items, ""])}
        style={ADD}
      >
        <Plus size={12} /> Add
      </button>
    </div>
  );
}

function PortList({
  ports,
  onChange,
}: {
  ports: number[];
  onChange: (ports: number[]) => void;
}) {
  // String buffer so blank rows can exist while typing; only finite,
  // in-range, non-disallowed values flow back to the parent.
  const [buffer, setBuffer] = useState<string[]>(() => ports.map(String));

  useEffect(() => {
    const fromBuffer = buffer
      .map((s) => parseInt(s, 10))
      .filter(
        (n) =>
          Number.isFinite(n) &&
          n >= 1 &&
          n <= 65535 &&
          !DISALLOWED_OPEN_PORTS.has(n),
      );
    const same =
      fromBuffer.length === ports.length &&
      fromBuffer.every((n, i) => n === ports[i]);
    if (!same) setBuffer(ports.map(String));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ports]);

  const commit = (next: string[]) => {
    setBuffer(next);
    const valid: number[] = [];
    for (const s of next) {
      const n = parseInt(s, 10);
      if (
        Number.isFinite(n) &&
        n >= 1 &&
        n <= 65535 &&
        !DISALLOWED_OPEN_PORTS.has(n)
      ) {
        valid.push(n);
      }
    }
    onChange(valid);
  };

  const portError = (raw: string): string | null => {
    if (raw === "") return null;
    const n = parseInt(raw, 10);
    if (!Number.isFinite(n) || String(n) !== raw.trim()) return "not a number";
    if (n < 1 || n > 65535) return "out of range";
    if (DISALLOWED_OPEN_PORTS.has(n)) {
      const disallowed = [...DISALLOWED_OPEN_PORTS].sort((a, b) => a - b).join("/");
      return `too generic (${disallowed} disallowed)`;
    }
    return null;
  };

  return (
    <div>
      {buffer.map((raw, i) => {
        const err = portError(raw);
        return (
          <div key={i} style={ROW}>
            <input
              type="number"
              min={1}
              max={65535}
              value={raw}
              onChange={(e) => {
                const next = [...buffer];
                next[i] = e.target.value;
                commit(next);
              }}
              placeholder="2202"
              style={{
                ...MONO,
                borderColor: err ? "var(--danger)" : undefined,
              }}
            />
            {err && (
              <span style={{ color: "var(--danger)", fontSize: 11 }}>
                {err}
              </span>
            )}
            <RemoveButton
              onClick={() => commit(buffer.filter((_, j) => j !== i))}
            />
          </div>
        );
      })}
      <button
        type="button"
        onClick={() => commit([...buffer, ""])}
        style={ADD}
      >
        <Plus size={12} /> Add port
      </button>
    </div>
  );
}

function TxtFilterEditor({
  txt,
  onChange,
}: {
  txt: Record<string, string> | undefined;
  onChange: (txt: Record<string, string> | undefined) => void;
}) {
  const entries = txt ? Object.entries(txt) : [];
  if (entries.length === 0) {
    return (
      <button
        type="button"
        onClick={() => onChange({ "": "" })}
        style={{ ...ADD, marginLeft: "var(--space-md)" }}
      >
        <Plus size={12} /> Add TXT-record filter
      </button>
    );
  }
  const txtMonoSm: React.CSSProperties = {
    fontFamily: "var(--font-mono)",
    fontSize: 11,
  };
  return (
    <div style={{ marginLeft: "var(--space-md)" }}>
      {entries.map(([k, v], idx) => (
        <div key={idx} style={ROW}>
          <input
            type="text"
            placeholder="key (e.g. manufacturer)"
            value={k}
            onChange={(e) => {
              const next: Record<string, string> = {};
              entries.forEach(([kk, vv], j) => {
                next[j === idx ? e.target.value : kk] = vv;
              });
              onChange(next);
            }}
            style={{ width: 160, ...txtMonoSm }}
          />
          <input
            type="text"
            placeholder="value (e.g. Shure)"
            value={v}
            onChange={(e) => onChange({ ...txt, [k]: e.target.value })}
            style={{ flex: 1, ...txtMonoSm }}
          />
          <RemoveButton
            onClick={() => {
              const next = { ...txt };
              delete next[k];
              onChange(Object.keys(next).length > 0 ? next : undefined);
            }}
          />
        </div>
      ))}
      <button
        type="button"
        onClick={() => onChange({ ...(txt ?? {}), "": "" })}
        style={{ ...ADD, fontSize: 11 }}
      >
        <Plus size={10} /> TXT pair
      </button>
    </div>
  );
}

function ExtractEditor({
  rules,
  onChange,
}: {
  rules: Record<string, DriverDiscoveryExtractRule>;
  onChange: (rules: Record<string, DriverDiscoveryExtractRule>) => void;
}) {
  const entries = Object.entries(rules);

  const setKey = (oldKey: string, newKey: string) => {
    const out: Record<string, DriverDiscoveryExtractRule> = {};
    for (const [k, v] of entries) out[k === oldKey ? newKey : k] = v;
    onChange(out);
  };
  const setValue = (key: string, rule: DriverDiscoveryExtractRule) =>
    onChange({ ...rules, [key]: rule });
  const remove = (key: string) => {
    const out = { ...rules };
    delete out[key];
    onChange(out);
  };

  return (
    <div>
      {entries.map(([key, rule]) => {
        const isRegex = typeof rule === "object" && rule !== null;
        return (
          <div
            key={key}
            style={{
              display: "grid",
              gridTemplateColumns: "150px 80px 1fr 60px auto",
              gap: "var(--space-xs)",
              alignItems: "center",
              marginBottom: "var(--space-xs)",
            }}
          >
            <input
              type="text"
              value={key}
              placeholder="field name"
              onChange={(e) => setKey(key, e.target.value)}
              style={MONO}
            />
            <select
              value={isRegex ? "regex" : "literal"}
              onChange={(e) =>
                setValue(
                  key,
                  e.target.value === "regex"
                    ? {
                        regex: typeof rule === "string" ? rule : rule.regex,
                        group: 1,
                      }
                    : typeof rule === "object"
                      ? rule.regex
                      : rule,
                )
              }
            >
              <option value="literal">literal</option>
              <option value="regex">regex</option>
            </select>
            <input
              type="text"
              value={isRegex ? rule.regex : (rule as string)}
              placeholder={isRegex ? "model=([^,]+)" : "static value"}
              onChange={(e) =>
                setValue(
                  key,
                  isRegex
                    ? { regex: e.target.value, group: rule.group ?? 1 }
                    : e.target.value,
                )
              }
              style={MONO}
            />
            {isRegex ? (
              <input
                type="number"
                min={0}
                value={rule.group ?? 1}
                onChange={(e) =>
                  setValue(key, {
                    regex: rule.regex,
                    group: parseInt(e.target.value) || 0,
                  })
                }
                title="Capture group"
              />
            ) : (
              <span />
            )}
            <RemoveButton onClick={() => remove(key)} />
          </div>
        );
      })}
      <button
        type="button"
        onClick={() => {
          let candidate = "field";
          let i = 1;
          while (candidate in rules) candidate = `field${++i}`;
          onChange({ ...rules, [candidate]: "" });
        }}
        style={ADD}
      >
        <Plus size={12} /> Add extract field
      </button>
      <div style={HELP}>
        Optional metadata pulled from the response. Surfaced in scan
        results' "Why?" reveal so users see what identified the device.
      </div>
    </div>
  );
}
