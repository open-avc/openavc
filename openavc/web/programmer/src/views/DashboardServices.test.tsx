import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DashboardServices } from "./DashboardServices";
import type { ISCConfig } from "../api/types";

const ISC_ON: ISCConfig = {
  enabled: true,
  shared_state: ["var.*"],
  auth_key: "",
  peers: ["10.0.0.5", "10.0.0.6"],
  allowed_remote_commands: [],
};

function record(name: string, state: string, reason = ""): Record<string, unknown> {
  return {
    [`system.service.${name}.state`]: state,
    [`system.service.${name}.reason`]: reason,
    [`system.service.${name}.since`]: "2026-11-30T10:00:00+00:00",
  };
}

function draw(liveState: Record<string, unknown>, isc?: ISCConfig) {
  return render(<DashboardServices liveState={liveState} isc={isc} />);
}

function lineOf(label: string): HTMLElement {
  const line = screen.getByText(label).closest("[data-service]");
  if (!line) throw new Error(`no line for ${label}`);
  return line as HTMLElement;
}

describe("DashboardServices", () => {
  it("draws Inter-System from its record, not as running whenever the project enables it", () => {
    draw(record("isc", "retrying", "Cannot reach Lobby 2."), ISC_ON);
    const line = lineOf("Inter-System");
    expect(line.textContent).toContain("Retrying");
    expect(line.textContent).toContain("Cannot reach Lobby 2.");
    expect(line.textContent).not.toContain("Running");
    expect(line.textContent).toContain("2 manual peers · 1 shared pattern");
  });

  it("says Inter-System did not start, with its reason", () => {
    draw(record("isc", "failed_to_start", "Inter-System Communication did not start."), ISC_ON);
    expect(lineOf("Inter-System").textContent).toContain("Did not start");
    expect(lineOf("Inter-System").textContent).toContain("Inter-System Communication did not start.");
  });

  it("says Inter-System is off, and why, when its record says why", () => {
    draw(record("isc", "off", "Inter-System Communication is switched off for this whole system."), ISC_ON);
    const line = lineOf("Inter-System");
    expect(line.textContent).toContain("Off");
    expect(line.textContent).toContain("switched off for this whole system");
  });

  it("draws no Inter-System line when it is off with no reason, whatever the project says", () => {
    // A project edit not yet saved and loaded asks nothing of the server.
    draw({ ...record("isc", "off"), ...record("update_checks", "running") }, ISC_ON);
    expect(screen.queryByText("Inter-System")).toBeNull();
    expect(lineOf("Check for updates").textContent).toContain("Running");
  });

  it("draws a line for each service that is switched on, and none for one that is off", () => {
    draw({
      ...record("mdns_announcement", "running"),
      ...record("cloud_agent", "given_up", "This system's key was refused. Pair it again."),
      ...record("cloud_certificate", "off"),
      ...record("update_checks", "running"),
    });
    expect(lineOf("Advertise on the network").textContent).toContain("Running");
    const cloud = lineOf("Cloud connection");
    expect(cloud.textContent).toContain("Stopped trying");
    expect(cloud.textContent).toContain("This system's key was refused. Pair it again.");
    expect(screen.queryByText("Trusted certificate")).toBeNull();
    expect(screen.queryByText("Panel software updates")).toBeNull();
  });

  it("says nothing while every service is off", () => {
    const { container } = draw({ ...record("isc", "off"), ...record("update_checks", "off") });
    expect(container.textContent).toBe("");
  });
});
