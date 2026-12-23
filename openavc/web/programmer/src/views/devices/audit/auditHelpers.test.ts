import { describe, expect, it } from "vitest";
import type {
  AuditReportDriver,
  AuditConflictDevice,
  AuditDriverRun,
  AuditListen,
  AuditReport,
  AuditSessionState,
  AuditTrafficEntry,
} from "../../../api/auditClient";
import {
  ACTIVITY_LABELS,
  ACTIVITY_ORDER,
  applyAuditMessage,
  checkStarted,
  endedReportText,
  fileSize,
  parseCommunities,
  pauseNotice,
  publishedSecretNotices,
  trafficEntryText,
  updateNote,
  appendTraffic,
  childCountText,
  currentRun,
  displayBytes,
  LIVE_TRAFFIC_KEPT,
  secondsLeft,
  canKeepListening,
  statusValue,
  previewStageLabel,
  previewRequestLines,
  PREVIEW_STAGES,
  stepFor,
  summaryLines,
  driverLines,
  signalDrivers,
  verdictDrivers,
  commandProgress,
  commandStatus,
  commandsLeaveNotes,
  autoPassTag,
  commandsSending,
  autoPassShown,
  autoHeld,
  mergeCommands,
} from "./auditHelpers";

function session(overrides: Partial<AuditSessionState> = {}): AuditSessionState {
  return {
    session_id: "abc123",
    status: "active",
    target: { address: "widget.local", ip: "10.0.0.50" },
    options: { extended: false, snmp_communities: 0 },
    started_at: 1,
    ended_at: null,
    steps: ["target"],
    paused: [],
    report_name: null,
    tester: {},
    check: {
      status: "running",
      error: "",
      activities: ACTIVITY_ORDER.map((key) => ({
        key, status: "pending", message: "", started_at: null, finished_at: null,
      })),
      result: null,
    },
    ...overrides,
  };
}

function device(name: string): AuditConflictDevice {
  return {
    device_id: name.toLowerCase().replace(/ /g, "_"), device_name: name, driver: "acme",
    transport: "tcp", host: "10.0.0.50", port: 23, bridge: "", connected: true, paused: false,
  };
}

describe("where the wizard picks up", () => {
  it("starts at the device step with no session", () => {
    expect(stepFor(null)).toBe("target");
  });
  it("returns to the network check for a running audit", () => {
    expect(stepFor(session({ steps: ["target", "network_check"] }))).toBe("network");
  });
  it("returns to the driver choice once the person made one", () => {
    expect(stepFor(session({ steps: ["target", "network_check", "driver"] }))).toBe("driver");
  });
  it("returns to the report once the person reached it", () => {
    expect(stepFor(session({ steps: ["target", "network_check", "report"] }))).toBe("report");
  });
  it("knows when a report can be taken", () => {
    expect(checkStarted(null)).toBe(false);
    const idle = session();
    idle.check!.status = "idle";
    expect(checkStarted(idle)).toBe(false);
    expect(checkStarted(session())).toBe(true);
  });
});

describe("what an ended audit says about its report", () => {
  it("names the report it saved", () => {
    const ended = session({ status: "cancelled", report_name: "audit-widget.zip" });
    expect(endedReportText(ended)).toBe(
      "What it found up to then is saved in its report, audit-widget.zip.",
    );
  });
  it("says there is none when it ended before the network check", () => {
    const ended = session({ status: "cancelled" });
    ended.check!.status = "idle";
    expect(endedReportText(ended)).toBe("It ended before the network check, so there is no report.");
    expect(endedReportText(session({ status: "cancelled", check: null }))).toBe(
      "It ended before the network check, so there is no report.",
    );
  });
  it("never says the check had not run once it had", () => {
    const ended = session({ status: "cancelled" });
    ended.check!.status = "cancelled";
    expect(endedReportText(ended)).toBe("Its report could not be saved.");
  });
  it("points to Recent reports when the server restarted", () => {
    expect(endedReportText(session({ status: "gone" }))).toBe(
      "If it saved a report, the report is under Recent reports when you start a new audit.",
    );
  });
});

describe("a child type's count", () => {
  it("names the type by its label, singular or plural", () => {
    const labels = { one: "Processing Object", many: "Processing Objects" };
    expect(childCountText(labels, "object", 4)).toBe("Processing Objects: 4 found");
    expect(childCountText(labels, "object", 1)).toBe("Processing Object: 1 found");
    expect(childCountText(undefined, "zone", 8)).toBe("zone: 8 found");
  });
});

describe("messages from the server", () => {
  it("patches one activity from a progress message", () => {
    const before = session();
    const { session: after } = applyAuditMessage(before, [], {
      type: "audit.progress",
      session_id: "abc123",
      activity: {
        key: "ports", status: "done", message: "Open: 23.", started_at: 2, finished_at: 3,
      },
    });
    expect(after).not.toBe(before);
    const ports = after!.check!.activities.find((a) => a.key === "ports");
    expect(ports?.message).toBe("Open: 23.");
    expect(after!.check!.activities.find((a) => a.key === "web")?.status).toBe("pending");
  });

  it("replaces the session on a state message", () => {
    const next = session({ status: "finished" });
    const { session: after } = applyAuditMessage(session(), [], {
      type: "audit.state", session_id: "abc123", state: next,
    });
    expect(after).toBe(next);
  });

  it("appends timeline entries", () => {
    const entry = { t: 1, kind: "check.ports", text: "Open: 23." };
    const { timeline } = applyAuditMessage(session(), [], {
      type: "audit.timeline", session_id: "abc123", entry,
    });
    expect(timeline).toEqual([entry]);
  });

  it("ignores another session's messages and keeps its references", () => {
    const before = session();
    const timeline: never[] = [];
    const out = applyAuditMessage(before, timeline, {
      type: "audit.state", session_id: "someone-else", state: session({ status: "finished" }),
    });
    expect(out.session).toBe(before);
    expect(out.timeline).toBe(timeline);
  });
});

describe("the words", () => {
  it("names one paused device", () => {
    expect(pauseNotice([device("Lobby Display")])).toBe(
      "Lobby Display in this project uses this device. OpenAVC pauses it while the audit " +
        "runs and reconnects it when you finish.",
    );
  });
  it("names several paused devices", () => {
    expect(pauseNotice([device("Lobby Display"), device("Hall Display"), device("Bar")])).toBe(
      "Lobby Display, Hall Display, and Bar in this project use this device. OpenAVC pauses " +
        "them while the audit runs and reconnects them when you finish.",
    );
  });
  it("does not claim to pause a device that is not running", () => {
    expect(pauseNotice([device("Lobby lights"), { ...device("Old projector"), running: false }])).toBe(
      "Lobby lights in this project uses this device. OpenAVC pauses it while the audit runs " +
        "and reconnects it when you finish. Old projector uses it too but is not running, so " +
        "there is nothing to pause.",
    );
    expect(pauseNotice([{ ...device("Old projector"), running: false }])).toBe(
      "Old projector in this project uses this device but is not running, so there is nothing " +
        "to pause.",
    );
  });
  it("says nothing when nothing needs pausing", () => {
    expect(pauseNotice([])).toBe("");
  });
  it("labels every activity, with no dashes", () => {
    for (const key of ACTIVITY_ORDER) {
      expect(ACTIVITY_LABELS[key]).toBeTruthy();
      expect(ACTIVITY_LABELS[key]).not.toMatch(/[—–]/);
    }
  });
  it("reads communities one per comma or line, public left out", () => {
    expect(parseCommunities(" widgets, public,\nrack-7 ,widgets")).toEqual(["widgets", "rack-7"]);
  });
  it("sizes files", () => {
    expect(fileSize(512)).toBe("512 bytes");
    expect(fileSize(20480)).toBe("20 KB");
    expect(fileSize(3 * 1024 * 1024)).toBe("3.0 MB");
  });
});

describe("the on-screen summary", () => {
  const report = {
    report_version: 1,
    complete: true,
    target: { address: "widget.local", ip: "10.0.0.50", hostname: null, same_subnet: true },
    device: {
      reported: {
        manufacturer: "Acme", model: "Widget 3000", firmware: "1.2", serial_number: null,
        device_name: null, hostname: null, mac: null,
      },
    },
    catalog: {},
    footprint: {
      ping: { result: "timeout" },
      mac: { address: "aa:bb:cc:00:11:22", source: "arp" },
      ports: { checked: 72, range: "standard", open: [23, 80], refused: [], filtered: [] },
      web: {
        "80": { status_line: "HTTP/1.0 401 Unauthorized", title: "Widget", www_authenticate: "Basic", error: "" },
      },
      mdns: { services: [{ service_type: "_acme._tcp.local" }] },
      ssdp: null,
      amx_ddp: null,
      snmp: { answered: false },
    },
    verdict: {} as AuditReport["verdict"],
    limits: [],
  } as unknown as AuditReport;

  it("reads in order and says each fact plainly", () => {
    expect(summaryLines(report)).toEqual([
      { label: "Device", value: "Acme Widget 3000" },
      { label: "Firmware", value: "1.2" },
      { label: "Address", value: "widget.local (10.0.0.50)" },
      { label: "MAC address", value: "aa:bb:cc:00:11:22" },
      { label: "Ping", value: "No answer" },
      { label: "Open ports", value: "23, 80" },
      { label: "Web pages", value: '80: HTTP/1.0 401 Unauthorized, "Widget", asks for sign-in' },
      { label: "Announcements", value: "mDNS (1 service)" },
      { label: "SNMP", value: "No answer" },
    ]);
  });

  it("names the WS-Discovery answer among what was heard", () => {
    const answered = {
      ...report,
      footprint: {
        ...report.footprint,
        ws_discovery: { types: ["AcmeCamera"], fields: { hardware: "Widget3000" } },
      },
    } as AuditReport;
    expect(summaryLines(answered).find((l) => l.label === "Announcements")).toEqual({
      label: "Announcements",
      value: "mDNS (1 service), WS-Discovery",
    });
  });

  it("says what the page a redirect led to answered, after the redirect", () => {
    const redirected = {
      ...report,
      footprint: {
        ...report.footprint,
        web: {
          "80": {
            url: "http://10.0.0.50:80/", status_line: "HTTP/1.1 301 Moved Permanently",
            title: "301 Moved Permanently", www_authenticate: null, error: "",
            followed: {
              url: "http://10.0.0.50:80/www/index.html", status_line: "HTTP/1.1 200 OK",
              title: "Widget 3000", www_authenticate: null, error: "",
            },
          },
        },
      },
    } as AuditReport;
    expect(summaryLines(redirected).find((l) => l.label === "Web pages")).toEqual({
      label: "Web pages",
      value:
        '80: HTTP/1.1 301 Moved Permanently, "301 Moved Permanently", ' +
        'then /www/index.html: HTTP/1.1 200 OK, "Widget 3000"',
    });
  });

  it("says which open ports the device named in its own announcement", () => {
    const announced = {
      ...report,
      footprint: {
        ...report.footprint,
        ports: { ...report.footprint.ports!, open: [23, 80, 7676], from_announcements: [7676] },
      },
    } as AuditReport;
    expect(summaryLines(announced).find((l) => l.label === "Open ports")).toEqual({
      label: "Open ports",
      value: "23, 80, 7676 (7676 named in the device's own announcement)",
    });
  });

  it("names the device by the name it gave the driver, with the one the network check heard beside it", () => {
    // A name heard over mDNS can be an id; the driver reads the device's own.
    const heard = {
      ...report,
      device: {
        ...report.device,
        reported: { ...report.device.reported, device_name: "acmeW100_0A1B2C" },
        reported_sources: { device_name: "mDNS" },
      },
    } as AuditReport;
    const value = (name: string, v: unknown, reported = true) => ({ name, value: v, reported });
    const ran = (variables: object[], connected_at: number | null = 100.5) =>
      ({ run: 0, driver: { id: "acme", name: "Acme", version: "1.0.0", modified: false },
        attempts: [{
          status: "done", error: "", started_at: 100, connected_at, declared: 3, reported: 1,
          offline: null, contract: { counts: {} }, unprompted_replies: { count: 0 }, drops: 0,
          reconnects: 0, traffic: { count: 2, sent: 1, received: 1, not_captured: false },
          status_table: { variables },
        }] }) as unknown as AuditReportDriver;
    const name = (r: AuditReport) => summaryLines(r).find((l) => l.label === "Name")?.value;

    expect(name(heard)).toBe("acmeW100_0A1B2C");
    expect(name({ ...heard, drivers: [ran([value("speaker_name", "Lobby")])] })).toBe(
      "Lobby (as the driver read it; acmeW100_0A1B2C from mDNS)",
    );
    // The same name either way is said once.
    expect(name({ ...heard, drivers: [ran([value("device_name", "ACMEW100_0a1b2c")])] })).toBe(
      "ACMEW100_0a1b2c (as the driver read it)",
    );
    // Only a value the device reported, on an attempt that connected, counts.
    expect(name({ ...heard, drivers: [ran([value("system_name", "Lobby", false)])] })).toBe("acmeW100_0A1B2C");
    expect(name({ ...heard, drivers: [ran([value("system_name", "Lobby")], null)] })).toBe("acmeW100_0A1B2C");
    // Nothing heard on the network: the driver's name stands alone.
    expect(name({ ...report, drivers: [ran([value("system_name", "Lobby")])] })).toBe(
      "Lobby (as the driver read it)",
    );
  });

  it("adds what each driver did, and names the driver when there are several", () => {
    const attempt = {
      status: "done", error: "", started_at: 100, connected_at: 100.5, declared: 7,
      reported: 5, offline: null, contract: { counts: { unmatched_response: 3 } },
      unprompted_replies: { count: 0 }, drops: 0, reconnects: 0,
      traffic: { count: 40, sent: 12, received: 28, not_captured: false },
    };
    const failed = {
      ...attempt, connected_at: null, reported: 0, contract: { counts: {} },
      offline: { code: "auth_failed", detail: "The device refused the password.", next_step: "" },
    };
    const one = { run: 0, driver: { id: "acme", name: "Acme", version: "1.2.0", modified: false },
      attempts: [attempt] } as unknown as AuditReportDriver;
    expect(driverLines([one])).toEqual([
      { label: "Driver", value: "Acme 1.2.0" },
      { label: "Connected", value: "Yes, 0.5 s after starting" },
      { label: "Replies", value: "28 received for 12 sent" },
      { label: "Status values", value: "5 of 7 reported" },
      { label: "Unmatched replies", value: "3 matched none of the driver's rules" },
    ]);
    const two = { run: 1, driver: { id: "acme2", name: "Acme Two", version: "", modified: true },
      attempts: [failed] } as unknown as AuditReportDriver;
    const unused = { run: 2, driver: { id: "x", name: "X", version: "", modified: false },
      attempts: [] } as unknown as AuditReportDriver;
    expect(driverLines([one, two, unused]).map((l) => l.label)).toEqual([
      "Driver (1)", "Connected (1)", "Replies (1)", "Status values (1)", "Unmatched replies (1)",
      "Driver (2)", "Connected (2)", "Status values (2)",
    ]);
    expect(driverLines([two])[0].value).toBe("Acme Two, a modified copy");
    expect(driverLines([two])[1].value).toBe("No: The device refused the password.");
    // What the person entered names the device ahead of what it reported.
    const entered = {
      ...report,
      device: { ...report.device, entered: { manufacturer: "Acme", model: "W-100", firmware: null } },
    } as AuditReport;
    expect(summaryLines(entered).slice(0, 2)).toEqual([
      { label: "Device", value: "Acme W-100" },
      { label: "Firmware", value: "1.2" },
    ]);
  });

  it("says when the device sent nothing back and how often the link dropped", () => {
    // The BLU-100 with no design loaded: connected, every value the driver's
    // own, nothing received, a drop a minute on its liveness check.
    const attempt = {
      status: "done", error: "", started_at: 100, connected_at: 100.1, declared: 4,
      reported: 0, set_by_driver: 3, offline: null, contract: { counts: {} },
      unprompted_replies: { count: 0 }, drops: 10, reconnects: 10,
      traffic: { count: 1237, sent: 1237, received: 0, not_captured: false },
    };
    const blu = { run: 0, driver: { id: "acme", name: "Acme", version: "1.0.3", modified: false },
      attempts: [attempt] } as unknown as AuditReportDriver;
    expect(driverLines([blu])).toEqual([
      { label: "Driver", value: "Acme 1.0.3" },
      { label: "Connected", value: "Yes, 0.1 s after starting" },
      { label: "Replies", value: "None: the device sent nothing back to 1237 messages" },
      { label: "Status values", value: "0 of 4 reported, 3 more set by the driver itself" },
      { label: "Dropped while listening", value: "10 times, reconnected 10 times" },
    ]);
  });

  it("says the suggested confidence and what holds it back", () => {
    const attempt = {
      status: "done", error: "", started_at: 100, connected_at: 100.1, declared: 2,
      reported: 2, offline: null, contract: { counts: {} }, unprompted_replies: { count: 0 },
      drops: 0, reconnects: 0, traffic: { count: 9, sent: 4, received: 5, not_captured: false },
    };
    const run = { run: 0, driver: { id: "acme", name: "Acme", version: "1.0.0", modified: false },
      attempts: [attempt],
      suggested_confidence: { level: "partial", reasons: [
        { held: true, text: "Connected." },
        { held: false, text: "1 of 2 commands tried were confirmed; not: Set Volume." },
      ] } } as unknown as AuditReportDriver;
    expect(driverLines([run]).slice(-2)).toEqual([
      { label: "Suggested confidence", value: "Partial support" },
      { label: "Why not full support", value: "1 of 2 commands tried were confirmed; not: Set Volume." },
    ]);
  });

  it("says when the device confirmed a command the person could not see", () => {
    // An amp's mute makes no sound in an empty room: the person can't tell,
    // and the device's own read-back is what confirmed it, so the suggested
    // confidence is full beside "could not tell".
    const attempt = {
      status: "done", error: "", started_at: 100, connected_at: 100.1, declared: 2,
      reported: 2, offline: null, contract: { counts: {} }, unprompted_replies: { count: 0 },
      drops: 0, reconnects: 0, traffic: { count: 9, sent: 4, received: 5, not_captured: false },
    };
    const confirmed = { outcome: "confirmed" };
    const muted = (label: string, effects: unknown[]) => ({
      command: label, label, error: "", sent_nothing: false, restart: null, effects, query: null,
      answer: { answer: "cant_tell", note: "", at: 1 },
    });
    const run = { run: 0, driver: { id: "acme", name: "Acme", version: "1.0.0", modified: false },
      attempts: [attempt],
      commands: { trials: [muted("Mute", [confirmed]), muted("Unmute", [confirmed])], changed: [] },
    } as unknown as AuditReportDriver;
    expect(driverLines([run]).find((l) => l.label === "Did it happen")).toEqual({
      label: "Did it happen", value: "2 could not tell; the device read back what each one set",
    });
    const one = { ...run, commands: { trials: [muted("Mute", [confirmed]), muted("Unmute", [])],
      changed: [] } } as unknown as AuditReportDriver;
    expect(driverLines([one]).find((l) => l.label === "Did it happen")?.value).toBe(
      "2 could not tell; the device read back what 1 of them set",
    );
  });

  it("names the drivers a verdict points at, in its order, with each one's signals", () => {
    const port = {
      tier: "enrichment" as const, source: "open_port:23", data: { kind: "open_port", value: 23 },
      text: "Port 23 is open", at: 0,
    };
    const vendor = {
      tier: "enrichment" as const, source: "vendor_string:acme",
      data: { kind: "vendor_string", value: "acme", raw: "ACME Widget", source_probe_id: "greeting:23" },
      text: 'Manufacturer "acme" named in the greeting on port 23', at: 0,
    };
    const lone = {
      tier: "enrichment" as const, source: "hostname:w1", data: { kind: "hostname", value: "w1" },
      text: "Hostname w1 observed", at: 0,
    };
    const verdict = {
      // The server's order: the matcher's candidate first.
      drivers: {
        acme_widget: { name: "Acme Widget", manufacturer: "Acme", installed: false },
        other_box: { name: "Other Box", manufacturer: "Other", installed: false },
      },
      explanation: {
        signals: [
          { source: "open_port:23", tier: "enrichment" as const, strong: false, drivers: ["other_box", "acme_widget"], evidence: port },
          { source: "vendor_string:acme", tier: "enrichment" as const, strong: false, drivers: ["acme_widget"], evidence: vendor },
          { source: "hostname:w1", tier: "enrichment" as const, strong: false, drivers: [], evidence: lone },
        ],
        drivers: { other_box: ["open_port:23"], acme_widget: ["open_port:23", "vendor_string:acme"] },
        strong_drivers: [],
      },
    };
    expect(verdictDrivers(verdict)).toEqual([
      { id: "acme_widget", name: "Acme Widget", signals: [port, vendor] },
      { id: "other_box", name: "Other Box", signals: [port] },
    ]);
    expect(signalDrivers(verdict, port)).toEqual(["Other Box", "Acme Widget"]);
    expect(signalDrivers(verdict, lone)).toEqual([]);
    expect(signalDrivers(verdict, { tier: "enrichment", source: "nowhere", data: {}, text: "nowhere", at: 0 }))
      .toBeNull();
  });
});

describe("showing bytes and the connection preview", () => {
  it("says what a web request asked, and what came of it", () => {
    const row = (direction: string, text: string, meta: Record<string, unknown>) =>
      trafficEntryText({ channel: "http", direction, text, hex: "", meta });
    const asked = { method: "GET", target: "/power" };
    expect(row("tx", "", asked)).toBe("GET /power");
    expect(row("tx", "on", { method: "POST", target: "/power" })).toBe('POST /power, body "on"');
    expect(row("rx", "on", { ...asked, status: 200, reason: "OK" })).toBe(
      '200 OK for GET /power, body "on"',
    );
    expect(row("rx", "", { ...asked, status: 401 })).toBe("401 for GET /power");
    expect(row("rx", "", { ...asked, error: "timed out" })).toBe("GET /power failed: timed out");
  });

  it("writes text out with its line endings, and anything else as hex", () => {
    expect(displayBytes("PWR?\r", "5057523f0d")).toBe('"PWR?\\r"');
    expect(displayBytes("\xaa\x11\x01", "aa1101")).toBe("aa 11 01");
    expect(displayBytes("", "")).toBe("");
  });
  it("names each stage, with its cadence", () => {
    expect(previewStageLabel("connect_check", 0, 0)).toBe("Connection check");
    expect(previewStageLabel("sign_in", 0, 0)).toBe("Sign in");
    expect(previewStageLabel("poll", 10, 0)).toBe("Status polling, every 10 seconds");
    expect(previewStageLabel("poll", 1, 0)).toBe("Status polling, every second");
    expect(previewStageLabel("keep_alive", 0, 30)).toBe("Keep-alive check, every 30 seconds");
  });
  it("shows every stage, the connection check first", () => {
    expect(PREVIEW_STAGES).toEqual(["connect_check", "sign_in", "start_up", "poll", "keep_alive"]);
  });
  it("writes a request out with its headers, then its body", () => {
    const request = {
      stage: "poll" as const,
      kind: "request" as const,
      method: "PUT",
      target: "/api/gain",
      headers: { host: "10.0.0.5", "content-type": "application/json", authorization: "Bearer ***" },
      body: '{"gain":3}',
    };
    expect(previewRequestLines(request)).toEqual([
      "PUT /api/gain",
      "host: 10.0.0.5",
      "content-type: application/json",
      "authorization: Bearer ***",
      '{"gain":3}',
    ]);
    expect(previewRequestLines({ ...request, method: "HEAD", target: "/", headers: {}, body: "" })).toEqual([
      "HEAD /",
    ]);
  });
  it("takes the last run as the current one", () => {
    expect(currentRun(null)).toBeNull();
    expect(currentRun(session({ runs: [] }))).toBeNull();
  });
});

describe("connect and listen", () => {
  const entry = (seq: number): AuditTrafficEntry => ({
    seq, t: seq, direction: "tx", channel: "tcp", hex: "41", text: "A",
  });

  it("keeps the newest traffic, for this audit only", () => {
    const one = appendTraffic([], { type: "audit.traffic", session_id: "abc123", entries: [entry(1)] }, "abc123");
    expect(one.map((e) => e.seq)).toEqual([1]);
    expect(appendTraffic(one, { type: "audit.traffic", session_id: "other", entries: [entry(2)] }, "abc123")).toBe(one);
    const many = Array.from({ length: LIVE_TRAFFIC_KEPT + 5 }, (_, i) => entry(i));
    const kept = appendTraffic([], { type: "audit.traffic", session_id: "abc123", entries: many }, "abc123");
    expect(kept.length).toBe(LIVE_TRAFFIC_KEPT);
    expect(kept[0].seq).toBe(5);
  });

  it("patches one run's listening state", () => {
    const s = session({
      runs: [{ index: 0, choice: {} as never, started_at: 1, finished_at: null, active: true, connection: null }],
    });
    const listen = { status: "listening" } as unknown as AuditListen;
    const next = applyAuditMessage(s, [], { type: "audit.listen", session_id: "abc123", run: 0, listen });
    expect(next.session?.runs?.[0].listen).toBe(listen);
    const ignored = applyAuditMessage(s, [], { type: "audit.listen", session_id: "abc123", run: 3, listen });
    expect(ignored.session).toBe(s);
  });

  it("offers Keep listening only while something can still listen", () => {
    const listen = (status: string, error = "") => ({ status, error }) as unknown as AuditListen;
    for (const status of ["listening", "done", "not_connected"]) {
      expect(canKeepListening(listen(status))).toBe(true);
    }
    // A window that ended before the driver connected: the driver keeps trying.
    expect(canKeepListening(listen("failed"))).toBe(true);
    // The attempt failed with an error: nothing is running to listen with.
    expect(canKeepListening(listen("failed", "The driver could not start: no room for it"))).toBe(false);
    expect(canKeepListening(listen("connecting"))).toBe(false);
    expect(canKeepListening(listen("stopped"))).toBe(false);
  });

  it("counts down only while listening", () => {
    const listen = { status: "listening", ends_at: 110 } as unknown as AuditListen;
    expect(secondsLeft(listen, 100.2)).toBe(10);
    expect(secondsLeft({ ...listen, status: "done" }, 100)).toBeNull();
    expect(secondsLeft(undefined, 100)).toBeNull();
  });

  it("says a value was not reported rather than showing nothing", () => {
    const v = { name: "power", label: "Power", type: "boolean", value: null, reported: false,
      first_reported_at: null, problem: "", sources: [] };
    expect(statusValue(v)).toBe("Not reported");
    expect(statusValue({ ...v, reported: true, value: false })).toBe("No");
    expect(statusValue({ ...v, reported: true, value: 12 })).toBe("12");
  });
});

describe("publishedSecretNotices", () => {
  const run = (published?: string[]) =>
    ({
      index: 0,
      choice: { driver_id: "acme_box", identity: { name: "Acme Box" } },
      published_secrets: published,
    }) as unknown as AuditDriverRun;

  it("says which typed credential is the driver's published default", () => {
    expect(publishedSecretNotices([run(["Password"])])).toEqual([
      "The password used for Acme Box is the driver's published default. The report " +
        "masks it where it was sent, but anyone can read the default in the driver.",
    ]);
    expect(publishedSecretNotices([run(["Username", "PSK"])])[0]).toMatch(
      /^The username and PSK used for Acme Box are .* masks them where they were sent/,
    );
  });

  it("says nothing otherwise", () => {
    expect(publishedSecretNotices([run([]), run(undefined)])).toEqual([]);
    expect(publishedSecretNotices(undefined)).toEqual([]);
  });
});

describe("updateNote", () => {
  it("says an update reaches the project's devices on the driver", () => {
    expect(updateNote(0)).toBe("");
    expect(updateNote(1)).toBe(
      "Updating also updates the device in this project that uses this driver, and it " +
        "reconnects with the new version.",
    );
    expect(updateNote(3)).toMatch(/^Updating also updates the 3 devices .* they reconnect/);
  });
});

describe("the automatic commands", () => {
  const auto = {
    status: "done" as const, can_try: 0, max_tries: 12, not_tried: [], left_changed: [], ended: "",
    summary: "2 commands were tried automatically, 1 put back, 1 with nothing to put back.",
    steps: [
      { try: 1, back: 2, command: "set_input", label: "Set Input", put_back: true },
      { try: 3, back: null, command: "set_mute", label: "Set Mute", put_back: null },
    ],
  };

  it("tags the commands it sent, and the one each put back", () => {
    const base = { number: 2, command: "set_input", label: "Set Input", params: {}, attempt: 1, batch: false,
      connect_attempt: 0, sent_at: 0, returned_at: null, ends_at: null };
    expect(autoPassTag({ ...base, audit_pass: { role: "put_back", of: 1 } } as never)).toBe(
      "automatic, to put command 1 back",
    );
    expect(autoPassTag({ ...base, audit_pass: { role: "try", of: null } } as never)).toBe("automatic");
    expect(autoPassTag(base as never)).toBe("");
  });

  it("does not hold the person back for an automatic command nobody answered", () => {
    const sent = { number: 1, command: "set_input", label: "Set Input", params: {}, attempt: 1, batch: false,
      connect_attempt: 0, sent_at: 0, returned_at: 1, ends_at: 2, status: "done", error: "" };
    expect(commandsLeaveNotes([], [{ ...sent, audit_pass: { role: "try", of: null } }] as never)).toEqual([]);
    expect(commandsLeaveNotes([], [sent] as never)).toEqual([
      '"Did it happen?" has no answer for the command sent (Set Input).',
    ]);
  });

  it("stands a command's row and the count on the person's own answer, not a later automatic send", () => {
    const base = { command: "set_input", label: "Set Input", params: {}, attempt: 1, batch: false,
      connect_attempt: 0, sent_at: 0, returned_at: 1, ends_at: 2, status: "done", error: "" };
    const mine = { ...base, number: 1, answer: { answer: "yes", note: "", at: 1 } };
    const tried = { ...base, number: 2, audit_pass: { role: "try", of: null } };
    const back = { ...base, number: 3, audit_pass: { role: "put_back", of: 2 } };
    const catalog = [{ name: "set_input", label: "Set Input" }] as never;
    expect(commandStatus([mine, tried, back] as never).text).toBe("Worked");
    expect(commandProgress(catalog, [mine, tried, back] as never)).toBe("1 of 1 command tried, 1 answered");
    expect(commandStatus([tried, back] as never).text).toBe("Tried automatically");
  });

  it("holds the start while anything else is sent, and shows only with something to say", () => {
    const idle = { ...auto, status: "idle" as const, steps: [], summary: "", can_try: 2 };
    const commands = { catalog: [], picker_state: {}, batch: null, current: null, trials: [], changed: [], auto: idle };
    expect(autoHeld(commands, false)).toBe(false);
    expect(autoHeld({ ...commands, current: 3 }, false)).toBe(true);
    expect(autoHeld(commands, true)).toBe(true);
    // Its own command being watched does not hold it: Stop is what shows then.
    expect(autoHeld({ ...commands, current: 3, auto: { ...idle, status: "running" } }, false)).toBe(false);
    expect(commandsSending({ ...commands, auto: { ...idle, status: "running" } })).toBe(true);
    expect(autoPassShown(idle)).toBe(true);
    expect(autoPassShown({ ...idle, can_try: 0 })).toBe(false);
    expect(autoPassShown({ ...idle, can_try: 0, not_tried: [{ command: "reboot", label: "Reboot", why: "x" }] })).toBe(true);
    expect(autoPassShown(undefined)).toBe(false);
  });

  it("keeps the last state of the automatic commands when an update leaves them out", () => {
    const merged = mergeCommands(undefined, { auto });
    expect(mergeCommands(merged, { current: 3 }).auto).toBe(auto);
  });
});

