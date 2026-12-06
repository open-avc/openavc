import { describe, it, expect, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import type { AuditSessionState } from "../../../../api/auditClient";
import type { DiscoveryEvidence } from "../../../../api/discoveryClient";
import { useAuditStore } from "../../../../store/auditStore";
import { NetworkCheckStep } from "./NetworkCheckStep";

// The network check's verdict: each signal is drawn as the line its evidence
// record carries, the server's words, under the driver it points at and in
// the "Why?" list. The record's data says otherwise here, so a line worded
// in the browser would show.

const SIGNAL: DiscoveryEvidence = {
  tier: "active_probe",
  source: "probe:custom_acme_widget_tcp",
  data: { kind: "probe", port: 23, response: { text: "ACME" } },
  text: "The line the server words",
  at: 0,
};

function session(): AuditSessionState {
  return {
    session_id: "s1",
    check: {
      status: "done",
      error: "",
      activities: [],
      result: {
        verdict: {
          state: "identified",
          sentence: "OpenAVC recognizes this device: Acme Widget.",
          identification: {
            state: "identified", driver_id: "acme_widget", candidates: [],
            source: SIGNAL.source, reason: "", evidence: [SIGNAL],
          },
          explanation: {
            signals: [{ source: SIGNAL.source, tier: SIGNAL.tier, strong: true, drivers: ["acme_widget"], evidence: SIGNAL }],
            drivers: { acme_widget: [SIGNAL.source] },
            strong_drivers: ["acme_widget"],
          },
          drivers: { acme_widget: { name: "Acme Widget", manufacturer: "Acme", installed: true } },
          checks: {},
          catalog: {},
        },
        evidence: [SIGNAL],
        device: null,
        limits: [],
        open_ports: [23],
      },
    },
  } as unknown as AuditSessionState;
}

beforeEach(() => {
  useAuditStore.setState({ session: session() });
});

describe("the network check's signals", () => {
  it("are drawn as the line each record carries, under the driver they point at", () => {
    render(<NetworkCheckStep />);
    expect(screen.getByText("The line the server words")).toBeTruthy();
  });

  it("are drawn as the same line in the Why? list", () => {
    render(<NetworkCheckStep />);
    fireEvent.click(screen.getByRole("button", { name: /Why\?/ }));
    expect(screen.getAllByText("The line the server words")).toHaveLength(2);
    expect(screen.getByText("Points at Acme Widget")).toBeTruthy();
  });
});
