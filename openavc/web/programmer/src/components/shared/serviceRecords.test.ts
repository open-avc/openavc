import { describe, expect, it } from "vitest";
import {
  SERVICE_LABEL,
  SERVICE_NAMES,
  SERVICE_STATES,
  SERVICE_STATE_WORD,
  serviceLine,
  serviceLines,
  serviceRecordsIn,
} from "./serviceRecords";

describe("serviceLines", () => {
  it("makes a line for each service that is not off, in the server's order", () => {
    const lines = serviceLines([
      { name: "update_checks", state: "running", reason: "", since: "2026-11-30T10:00:00+00:00" },
      { name: "isc", state: "retrying", reason: "Cannot reach Lobby 2.", since: "2026-11-30T11:00:00+00:00" },
      { name: "cloud_agent", state: "off", reason: "", since: "" },
    ]);
    expect(lines.map((l) => l.name)).toEqual(["isc", "update_checks"]);
    expect(lines[0]).toMatchObject({
      label: "Inter-System",
      word: "Retrying",
      tone: "attention",
      reason: "Cannot reach Lobby 2.",
      since: "2026-11-30T11:00:00+00:00",
    });
  });

  it("draws a service that gave up or did not start as a fault, with its reason", () => {
    const lines = serviceLines([
      { name: "cloud_agent", state: "given_up", reason: "This system's key was refused." },
      { name: "mdns_announcement", state: "failed_to_start", reason: "This server is not announcing itself." },
    ]);
    expect(lines.map((l) => [l.label, l.word, l.tone, l.reason])).toEqual([
      ["Advertise on the network", "Did not start", "fault", "This server is not announcing itself."],
      ["Cloud connection", "Stopped trying", "fault", "This system's key was refused."],
    ]);
  });

  it("draws an off service that says why, and not one that does not", () => {
    const lines = serviceLines([
      { name: "isc", state: "off", reason: "Inter-System Communication is switched off for this whole system." },
      { name: "cloud_agent", state: "off", reason: "" },
    ]);
    expect(lines.map((l) => [l.name, l.word, l.tone])).toEqual([["isc", "Off", "off"]]);
  });

  it("says no reason for a running service", () => {
    expect(serviceLine({ name: "isc", state: "running", reason: "left over" })?.reason).toBe("");
  });

  it("drops a name or a state it does not know, and a second record of one name", () => {
    expect(serviceLines([
      { name: "teleporter", state: "running" },
      { name: "isc", state: "exploded" },
      { name: "update_checks", state: "running" },
      { name: "update_checks", state: "retrying", reason: "second" },
    ]).map((l) => [l.name, l.state])).toEqual([["update_checks", "running"]]);
  });

  it("has a label for every service and a word for every state", () => {
    for (const name of SERVICE_NAMES) expect(SERVICE_LABEL[name]).toBeTruthy();
    for (const state of SERVICE_STATES) expect(SERVICE_STATE_WORD[state]).toBeTruthy();
  });
});

describe("serviceRecordsIn", () => {
  it("reads each written record out of live state, and none for a service with no state yet", () => {
    expect(serviceRecordsIn({
      "system.service.isc.state": "running",
      "system.service.isc.reason": "",
      "system.service.isc.since": "2026-11-30T10:00:00+00:00",
      "system.service.cloud_certificate.state": "retrying",
      "system.service.cloud_certificate.reason": "Asking OpenAVC Cloud for a certificate.",
      "system.update_available": "0.42.0",
    })).toEqual([
      { name: "isc", state: "running", reason: "", since: "2026-11-30T10:00:00+00:00" },
      {
        name: "cloud_certificate",
        state: "retrying",
        reason: "Asking OpenAVC Cloud for a certificate.",
        since: "",
      },
    ]);
  });
});
