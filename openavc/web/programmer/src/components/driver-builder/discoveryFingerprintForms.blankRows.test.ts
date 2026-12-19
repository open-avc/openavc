import { describe, it, expect } from "vitest";
import { withoutBlankFingerprintRows } from "./discoveryFingerprintForms";

// A fingerprint row added on the Discovery tab and left empty is left out of
// the save; one with anything written in it is sent as it is.

describe("a save's fingerprint rows", () => {
  it("leaves out an mDNS or SSDP row with nothing written in it", () => {
    const draft = { id: "acme_widget", discovery: { mdns: ["_acme._tcp.local.", ""], ssdp: [""], port_open: [23] } };
    expect(withoutBlankFingerprintRows(draft)).toEqual({
      id: "acme_widget",
      discovery: { mdns: ["_acme._tcp.local."], port_open: [23] },
    });
  });

  it("leaves out an AMX row with nothing written in it", () => {
    const draft = { discovery: { amx_ddp: [{ make: "" }, { make: "Acme", model_pattern: "W.*" }] } };
    expect(withoutBlankFingerprintRows(draft).discovery).toEqual({ amx_ddp: [{ make: "Acme", model_pattern: "W.*" }] });
  });

  it("leaves no discovery block when blank rows were all it had", () => {
    expect(withoutBlankFingerprintRows({ discovery: { mdns: [""] } }).discovery).toBeUndefined();
  });

  it("sends a row with a filter and no service as it is, so the missing service is named", () => {
    const row = { service: "", txt: { model: "W1" } };
    const draft = { discovery: { mdns: [row] } };
    expect(withoutBlankFingerprintRows(draft)).toBe(draft);
  });

  it("hands back the same draft when no row is blank", () => {
    const draft = { discovery: { mdns: ["_acme._tcp.local."] } };
    expect(withoutBlankFingerprintRows(draft)).toBe(draft);
  });
});
