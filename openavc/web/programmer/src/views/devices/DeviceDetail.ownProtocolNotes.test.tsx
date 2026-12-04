import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

/**
 * A device whose config holds commands, replies, state values or IR codes of
 * its own that its driver does not take (saved before the AI was refused
 * them, or brought in by an import) runs them over the driver's. Its page
 * says, in the server's sentences, what they replace and what they add.
 */

const mocks = vi.hoisted(() => ({
  getDevice: vi.fn(),
  getProject: vi.fn(),
  updateDevice: vi.fn(),
}));

vi.mock("../../api/restClient", () => ({
  getDevice: mocks.getDevice,
  getProject: mocks.getProject,
  updateDevice: mocks.updateDevice,
  deleteDevice: vi.fn(),
  getDeviceSettings: vi.fn(async () => ({ settings: {} })),
  installCommunityDriver: vi.fn(),
  reconnectDevice: vi.fn(),
  resumeDevice: vi.fn(),
  sendCommand: vi.fn(),
  setDeviceSetting: vi.fn(),
  testDeviceConnection: vi.fn(),
}));
vi.mock("../../api/auditClient", () => ({ getAuditDeviceTarget: vi.fn() }));

const liveState: Record<string, unknown> = {
  "device.disp.enabled": true,
  "device.disp.connected": true,
};
vi.mock("../../store/connectionStore", () => ({
  useConnectionStore: (selector: (s: unknown) => unknown) => selector({ liveState }),
}));

vi.mock("./ChildEntities", () => ({ ChildEntities: () => null }));
vi.mock("./DeviceStateLog", () => ({ DeviceStateLog: () => null }));
vi.mock("./DeviceProtocolLog", () => ({ DeviceProtocolLog: () => null }));
vi.mock("./QuickActions", () => ({ QuickActions: () => null }));
vi.mock("./InstalledEquipment", () => ({ InstalledEquipment: () => null }));
vi.mock("../../components/plugins/PluginExtensions", () => ({
  DevicePanelSlot: () => null,
  ContextActionRenderer: () => null,
}));

import { useProjectStore } from "../../store/projectStore";
import { DeviceDetail } from "./DeviceDetail";

const PROJECT = {
  devices: [{
    id: "disp", driver: "acme_widget", name: "Display", enabled: true,
    config: { display_id: 3, commands: { power_on: { send: "ON!" } }, ir_codes: { mute: { pronto: "0000" } } },
  }],
  connections: { disp: { host: "192.0.2.20" } },
  device_groups: [], macros: [], monitors: [],
  ui: { pages: [], master_elements: [] },
};

const REPLACED = "This device's own commands replace its driver's Power On, and add Reset.";
const NO_EDITOR = "Its driver does not take a device's own commands, so this page can only remove them.";

function device(notes?: string[]) {
  return {
    id: "disp", name: "Display", driver: "acme_widget", connected: true, enabled: true,
    commands: {}, driver_info: { config_schema: {} },
    ...(notes ? { own_protocol_notes: notes, own_protocol_sections: ["commands"] } : {}),
  };
}

function showPage() {
  render(<DeviceDetail deviceId="disp" onEdit={() => {}} onDeleted={() => {}} onDuplicate={() => {}} />);
}

describe("a device's own protocol over a driver that does not take it", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useProjectStore.setState({ project: PROJECT as never, dirty: false });
    mocks.getProject.mockResolvedValue(PROJECT);
  });

  it("says what the device's own replace and add", async () => {
    mocks.getDevice.mockResolvedValue(device([REPLACED, NO_EDITOR]));
    showPage();
    const banner = await screen.findByTestId("own-protocol-banner");
    expect(within(banner).getByText(REPLACED)).toBeTruthy();
    expect(within(banner).getByText(NO_EDITOR)).toBeTruthy();
    expect(within(banner).queryByText(/manufacturer/)).toBeNull();
  });

  it("removes them after a confirm, keeping the device's other settings", async () => {
    mocks.getDevice.mockResolvedValue(device([REPLACED, NO_EDITOR]));
    mocks.updateDevice.mockResolvedValue({ status: "updated" });
    showPage();
    const banner = await screen.findByTestId("own-protocol-banner");
    fireEvent.click(within(banner).getByRole("button", { name: "Remove them" }));
    expect(mocks.updateDevice).not.toHaveBeenCalled();

    mocks.getDevice.mockResolvedValue(device());
    fireEvent.click(await screen.findByRole("button", { name: "Remove" }));
    await waitFor(() => expect(mocks.updateDevice).toHaveBeenCalledTimes(1));
    // Only what the server named goes; the IR codes it did not name stay.
    expect(mocks.updateDevice).toHaveBeenCalledWith("disp", {
      config: { display_id: 3, ir_codes: { mute: { pronto: "0000" } } },
    });
    await waitFor(() => expect(screen.queryByTestId("own-protocol-banner")).toBeNull());
  });

  it("leaves them when the confirm is cancelled", async () => {
    mocks.getDevice.mockResolvedValue(device([REPLACED, NO_EDITOR]));
    showPage();
    const banner = await screen.findByTestId("own-protocol-banner");
    fireEvent.click(within(banner).getByRole("button", { name: "Remove them" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(mocks.updateDevice).not.toHaveBeenCalled();
    expect(screen.getByTestId("own-protocol-banner")).toBeTruthy();
  });

  it("shows nothing for a device with nothing of its own over its driver", async () => {
    mocks.getDevice.mockResolvedValue(device());
    showPage();
    expect(await screen.findAllByText("Display")).toBeTruthy();
    expect(screen.queryByTestId("own-protocol-banner")).toBeNull();
  });
});

describe("the rows of a device's own protocol it cannot use", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useProjectStore.setState({ project: PROJECT as never, dirty: false });
    mocks.getProject.mockResolvedValue(PROJECT);
  });

  it("lists each in the server's sentence", async () => {
    const problems = ["Response 2 sets no variable.", "Command 'x' is neither text to send nor a command's settings."];
    mocks.getDevice.mockResolvedValue({ ...device(), own_protocol_problems: problems });
    showPage();
    const banner = await screen.findByTestId("own-protocol-problems");
    for (const line of problems) expect(within(banner).getByText(line)).toBeTruthy();
    expect(within(banner).getByText(/cannot use these rows as written/)).toBeTruthy();
  });

  it("shows nothing when the device can use every row", async () => {
    mocks.getDevice.mockResolvedValue(device());
    showPage();
    expect(await screen.findAllByText("Display")).toBeTruthy();
    expect(screen.queryByTestId("own-protocol-problems")).toBeNull();
  });
});
