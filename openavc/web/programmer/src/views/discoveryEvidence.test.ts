import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { describeEvidence, portProbeLines } from "./discoveryEvidence";
import { cleanBannerText } from "./discoveryViewHelpers";
import type { DiscoveryEvidence } from "../api/discoveryClient";

const ev = (data: Record<string, unknown>): DiscoveryEvidence => ({ tier: "enrichment", source: "x", data, at: 0 });

// The platform's case table: tests/test_audit_signal_text.py runs it against
// audit/signal_text.py, the device audit report's evidence lines. Read off
// disk: the corpus lives outside this Vite project, and vitest runs with
// openavc/web/programmer as its cwd.
type SignalCase = { source?: string; data?: Record<string, unknown>; line: string };
type BannerCase = { raw: string; text: string; noise: number };
const corpus = JSON.parse(readFileSync(
  resolve(process.cwd(), "../../../tests/fixtures/signal_text_cases.json"), "utf-8",
)) as { names: Record<string, unknown>; signals: SignalCase[]; banners: BannerCase[] };

// The network check's driver names: the verdict's drivers, each id to its record.
const driverName = (id: string): string | undefined => {
  const entry = corpus.names[id];
  return entry && typeof entry === "object" ? (entry as { name?: string }).name : undefined;
};

describe("each signal, as the audit report says it", () => {
  it("has cases", () => {
    expect(corpus.signals.length).toBeGreaterThan(40);
    expect(corpus.banners.length).toBeGreaterThan(5);
  });

  for (const c of corpus.signals) {
    it(c.line, () => {
      const record: DiscoveryEvidence = { tier: "enrichment", source: c.source ?? "", data: c.data ?? {}, at: 0 };
      expect(describeEvidence(record, driverName).headline).toBe(c.line);
    });
  }

  for (const c of corpus.banners) {
    it(`reads the reply ${JSON.stringify(c.raw)} as ${JSON.stringify(c.text)}`, () => {
      const { text, noise } = cleanBannerText(c.raw);
      expect({ text, noise }).toEqual({ text: c.text, noise: c.noise });
    });
  }
});

describe("the detail beside a line", () => {
  it("says who answered a UDP probe, never the probe's own id", () => {
    expect(describeEvidence(ev({
      kind: "broadcast", source_id: "custom_acme_widget_udp", port: 9131,
      response: { ip: "10.0.0.50" },
    }))).toEqual({ headline: "UDP probe on port 9131 matched", detail: "response from 10.0.0.50" });
    expect(describeEvidence(ev({
      kind: "probe", source_id: "custom_acme_widget_tcp", port: 23, response: { text: "ACME W-100" },
    })).detail).toBeNull();
  });

  it("names the SSDP fields in words", () => {
    expect(describeEvidence(ev({
      kind: "ssdp", source_id: "urn:acme:device:W:1", manufacturer: "Acme", friendly_name: "Lobby",
    })).detail).toBe("manufacturer: Acme; name: Lobby");
  });

  it("quotes a manufacturer's name as the device wrote it, when that differs", () => {
    expect(describeEvidence(ev({
      kind: "vendor_string", value: "acme", raw: "ACME Widget", source_probe_id: "greeting:23",
    })).detail).toBe('"ACME Widget"');
    expect(describeEvidence(ev({
      kind: "vendor_string", value: "acme widgets", raw: "Acme Widgets", source_probe_id: "http_server:80",
    })).detail).toBeNull();
  });
});

describe("what each port received", () => {
  const names: Record<string, string> = { acme_widget: "Acme Widget", acme_gadget: "Acme Gadget" };
  const name = (id: string) => names[id];

  it("says a port in use by a project device was left alone", () => {
    expect(portProbeLines({
      "1515": {
        in_use_by: "Lobby Widget",
        probes: [{ probe_id: "custom_acme_widget_tcp", driver_id: "acme_widget", how: "in_use" }],
      },
    }, name)).toEqual([{
      port: "1515",
      text: "Port 1515: in use by Lobby Widget, so the scan did not connect to it.",
      title: "",
    }]);
  });

  it("says a port asked for a login and which probes were not sent", () => {
    const [line] = portProbeLines({
      "23": {
        greeting: "login_prompt",
        probes: [
          { probe_id: "custom_acme_widget_tcp", driver_id: "acme_widget", how: "greeting", matched: true },
          { probe_id: "custom_acme_gadget_tcp", driver_id: "acme_gadget", how: "login_prompt", matched: false },
          { probe_id: "custom_acme_panel_tcp", driver_id: "acme_panel", how: "login_prompt", matched: false },
        ],
      },
    }, name);
    expect(line.text).toBe("Port 23: asked for a login. 1 probe read its greeting, 2 probes not sent.");
    expect(line.title).toBe("Read its greeting: Acme Widget\nNot sent: Acme Gadget, acme_panel");
  });

  it("lists ports in number order and counts the probes that connected", () => {
    const lines = portProbeLines({
      "4321": {
        greeting: "silent",
        probes: [{ probe_id: "custom_acme_gadget_tcp", driver_id: "acme_gadget", how: "connected" }],
      },
      "23": {
        greeting: "spoke",
        probes: [{ probe_id: "custom_acme_widget_tcp", driver_id: "acme_widget", how: "greeting" }],
      },
    }, name);
    expect(lines.map((l) => l.text)).toEqual([
      "Port 23: 1 probe read its greeting.",
      "Port 4321: 1 probe connected.",
    ]);
  });

  it("has nothing to say for a device scanned before the record existed", () => {
    expect(portProbeLines(undefined)).toEqual([]);
  });
});
