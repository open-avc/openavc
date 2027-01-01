import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// A scanned device's card, opened. Three things the card used to get wrong:
// it offered "+ Add to Project" again after a reload for a device already in
// the project (only the card that was clicked remembered), it named a port
// shared by sibling models after whichever driver was read first, and it
// showed a Protocols row that nothing fills in ("None identified" on every
// device).

const mocks = vi.hoisted(() => ({
  results: {} as Record<string, unknown>,
  project: { devices: [] as unknown[], connections: {} as Record<string, unknown> },
}));

vi.mock("../api/restClient", () => ({
  discoveryGetSubnets: vi.fn(async () => ({ subnets: [] })),
  discoveryGetConfig: vi.fn(async () => ({
    snmp_enabled: true,
    snmp_community_set: false,
    gentle_mode: false,
  })),
  discoveryGetResults: vi.fn(async () => mocks.results),
  getSystemConfig: vi.fn(async () => ({ network: {} })),
  getNetworkAdapters: vi.fn(async () => ({ adapters: [] })),
  listDrivers: vi.fn(async () => [
    { id: "acme_widget_pro", name: "Acme Widget Pro", manufacturer: "Acme", category: "audio", commands: {}, config_schema: {} },
  ]),
  fetchCommunityDrivers: vi.fn(async () => []),
  discoveryStartScan: vi.fn(async () => ({})),
  discoveryCancelScan: vi.fn(async () => ({})),
  discoverySetConfig: vi.fn(async () => ({})),
}));

vi.mock("../components/collections/ExamplePage", () => ({ ExamplePageOffer: () => null }));

vi.mock("../store/projectStore", () => ({
  useProjectStore: (selector: (s: unknown) => unknown) => selector({ project: mocks.project }),
}));

vi.mock("../store/navigationStore", () => ({
  useNavigationStore: (selector: (s: unknown) => unknown) =>
    selector({ navigate: vi.fn(), setPendingDeviceId: vi.fn() }),
}));

vi.mock("../store/toastStore", () => ({ showError: vi.fn() }));

vi.mock("../components/shared/DeviceSettingsSetupDialog", () => ({
  DeviceSettingsSetupDialog: () => null,
  hasDriverSetupSettings: () => false,
}));

import { DiscoveryPanel } from "./DiscoveryView";
import { useDiscoveryStore } from "../store/discoveryStore";

const SCANNED = {
  ip: "10.0.0.5",
  name: "Acme Widget Pro",
  mac: null,
  hostname: null,
  manufacturer: "Acme",
  model: "Widget Pro",
  device_name: null,
  firmware: null,
  serial_number: null,
  open_ports: [17300],
  ports: [{ port: 17300, label: "Acme Widget Pro", in_use_by: null }],
  banners: {},
  category: "audio",
  alive: true,
  identification: {
    state: "identified",
    driver_id: "acme_widget_pro",
    candidates: ["acme_widget_pro"],
    source: "ssdp",
    reason: "SSDP model",
    evidence: [],
  },
  evidence_log: [],
  mdns_services: [],
  ssdp_info: null,
  snmp_info: null,
};

beforeEach(() => {
  useDiscoveryStore.getState().clear();
  mocks.results = {
    devices: [SCANNED],
    status: "complete",
    warnings: [],
  };
  mocks.project = { devices: [], connections: {} };
});

async function openCard() {
  render(<DiscoveryPanel />);
  const title = await screen.findByText("Acme Widget Pro");
  fireEvent.click(title);
  await screen.findByText(/Open Ports:/);
}

describe("a scanned device's card", () => {
  it("knows a device already in the project after a reload", async () => {
    mocks.project = {
      devices: [{ id: "acme_widget_pro_10_0_0_5", driver: "acme_widget_pro", name: "Acme Widget Pro", config: {} }],
      connections: { acme_widget_pro_10_0_0_5: { host: "10.0.0.5" } },
    };
    await openCard();
    expect(screen.getByText('In the project as "Acme Widget Pro".')).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Add to Project/ })).toBeNull();
  });

  it("offers Add to Project for a device the project does not have", async () => {
    await openCard();
    await waitFor(() => expect(screen.getByRole("button", { name: /Add to Project/ })).toBeTruthy());
  });

  it("says when a device gave itself its address, which nothing may reach", async () => {
    mocks.results = { ...mocks.results, devices: [{ ...SCANNED, ip: "169.254.10.7" }] };
    await openCard();
    expect(screen.getByText(/gave itself this address/)).toBeTruthy();
  });

  it("says nothing of an address the network gave", async () => {
    await openCard();
    expect(screen.queryByText(/gave itself this address/)).toBeNull();
  });

  it("lists each port as the server names it, a held one in use by its device", async () => {
    mocks.results = {
      ...mocks.results,
      devices: [{
        ...SCANNED,
        open_ports: [23, 8000],
        ports: [
          { port: 23, label: "Telnet", in_use_by: null },
          { port: 8000, label: null, in_use_by: null },
          { port: 17300, label: "Acme Widget Pro", in_use_by: "Lobby Widget" },
        ],
      }],
    };
    await openCard();
    expect(screen.getByText("23 (Telnet), 8000, 17300 (Acme Widget Pro, in use by Lobby Widget)")).toBeTruthy();
  });

  it("says no ports were found when it has none", async () => {
    mocks.results = { ...mocks.results, devices: [{ ...SCANNED, open_ports: [], ports: [] }] };
    await openCard();
    expect(screen.getByText("None detected")).toBeTruthy();
  });

  it("has no Protocols row", async () => {
    await openCard();
    expect(screen.queryByText("Protocols")).toBeNull();
    expect(screen.queryByText("None identified")).toBeNull();
  });

  it("says what identified it, and every signal under Why this match?, as the server words each one", async () => {
    // The record's data reads otherwise, so a line worded in the browser would show.
    const probe = {
      tier: "active_probe",
      source: "probe:custom_acme_widget_pro_tcp",
      data: { kind: "probe", port: 17300, response: { text: "ACME" } },
      text: "The line the server words",
      at: 0,
    };
    mocks.results = {
      ...mocks.results,
      devices: [{
        ...SCANNED,
        identification: { ...SCANNED.identification, source: probe.source, evidence: [probe] },
        evidence_log: [probe],
      }],
    };
    await openCard();
    expect(screen.getByText("The line the server words")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Why this match\?/ }));
    expect(screen.getAllByText("The line the server words")).toHaveLength(2);
  });

  it("is headed by the name the server gives the device, the model on its Model line", async () => {
    // An identified device is called by its driver's name, which the server
    // sends as `name` and Add to Project names the device too; the model
    // string the scan read is shown as it is, never as the heading.
    mocks.results = {
      ...mocks.results,
      devices: [{ ...SCANNED, name: "Acme Widget Pro", model: "WP3K-BRD" }],
    };
    await openCard();
    expect(screen.queryByText("Acme WP3K-BRD")).toBeNull();
    expect(screen.getByText("WP3K-BRD")).toBeTruthy();
  });
});

describe("a filtered list while a scan runs", () => {
  it("says the scan is still identifying devices", async () => {
    mocks.results = {
      devices: [{ ...SCANNED, manufacturer: null, model: null, identification: null }],
      status: "running",
      warnings: [],
    };
    render(<DiscoveryPanel />);
    fireEvent.click(await screen.findByLabelText("AV only"));
    expect(
      await screen.findByText(
        "No devices match the current filters yet. The scan is still identifying devices.",
      ),
    ).toBeTruthy();
  });
});
