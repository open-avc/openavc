import { describe, expect, it } from "vitest";
import { evidenceDetail, portProbeLines } from "./discoveryEvidence";
import type { DiscoveryEvidence } from "../api/discoveryClient";

// A record's line is the server's (its `text`, tests/test_audit_signal_text.py);
// the detail beside it is read off the record's data here.
const ev = (data: Record<string, unknown>): DiscoveryEvidence => ({
  tier: "enrichment", source: "x", data, text: "", at: 0,
});

describe("the detail beside a line", () => {
  it("says who answered a UDP probe, never the probe's own id", () => {
    expect(evidenceDetail(ev({
      kind: "broadcast", source_id: "custom_acme_widget_udp", port: 9131,
      response: { ip: "10.0.0.50" },
    }))).toBe("response from 10.0.0.50");
    expect(evidenceDetail(ev({
      kind: "probe", source_id: "custom_acme_widget_tcp", port: 23, response: { text: "ACME W-100" },
    }))).toBeNull();
  });

  it("names an mDNS instance and the first of its TXT fields", () => {
    expect(evidenceDetail(ev({
      kind: "mdns", source_id: "_acme._tcp", instance: "Lobby", txt: { model: "W-100", fw: "2.1" },
    }))).toBe("instance Lobby; TXT model=W-100, fw=2.1");
    expect(evidenceDetail(ev({ kind: "mdns", source_id: "_acme._tcp", txt: {} }))).toBeNull();
  });

  it("names the SSDP fields in words", () => {
    expect(evidenceDetail(ev({
      kind: "ssdp", source_id: "urn:acme:device:W:1", manufacturer: "Acme", friendly_name: "Lobby",
    }))).toBe("manufacturer: Acme; name: Lobby");
  });

  it("gives the SNMP description", () => {
    expect(evidenceDetail(ev({ kind: "snmp_pen", value: 99999, sysdescr: "Acme Widget" }))).toBe("Acme Widget");
  });

  it("quotes a manufacturer's name as the device wrote it, when that differs", () => {
    expect(evidenceDetail(ev({
      kind: "vendor_string", value: "acme", raw: "ACME Widget", source_probe_id: "greeting:23",
    }))).toBe('"ACME Widget"');
    expect(evidenceDetail(ev({
      kind: "vendor_string", value: "acme widgets", raw: "Acme Widgets", source_probe_id: "http_server:80",
    }))).toBeNull();
  });

  it("has none for a record said from its source alone", () => {
    expect(evidenceDetail(ev({}))).toBeNull();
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
