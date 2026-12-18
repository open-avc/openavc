import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// Edit Device saves what its form shows. Picking another driver keeps what
// belongs to the device (its address, its serial port or bridge port, its
// login) and takes the rest from the new driver. A connection setting the form
// no longer holds is removed rather than kept out of sight: a device moved off
// a bridge stops going through it.

vi.mock("../../api/restClient", () => ({
  listDrivers: vi.fn(),
  getDevice: vi.fn(() => Promise.resolve({})),
  updateDevice: vi.fn(() => Promise.resolve({ status: "updated", device_id: "x" })),
}));
vi.mock("../../api/systemClient", () => ({
  getSerialPorts: vi.fn(() => Promise.resolve({ ports: [] })),
}));

import * as api from "../../api/restClient";
import type { DeviceConfig, DriverInfo } from "../../api/types";
import { useProjectStore } from "../../store/projectStore";
import { carryOnDriverChange, EditDeviceDialog } from "./DeviceDialogs";

const driver = (over: Record<string, unknown>) =>
  ({ manufacturer: "Acme", category: "camera", commands: {}, ...over }) as unknown as DriverInfo;

const widget = driver({
  id: "acme_widget",
  name: "Acme Widget",
  transport: "tcp",
  transports: ["tcp", "serial"],
  default_config: { port: 23 },
  config_schema: {
    host: { type: "string", required: true, label: "IP Address" },
    port: { type: "integer", label: "Port" },
    password: { type: "string", secret: true, label: "Password" },
  },
});
const widgetPro = driver({
  id: "acme_widget_pro",
  name: "Acme Widget Pro",
  transport: "tcp",
  transports: ["tcp", "serial"],
  default_config: { port: 4352, baudrate: 19200 },
  config_schema: {
    host: { type: "string", required: true, label: "IP Address" },
    port: { type: "integer", label: "Port" },
    password: { type: "string", secret: true, label: "Password" },
  },
});
const networkOnly = driver({
  id: "acme_net",
  name: "Acme Net",
  transport: "http",
  default_config: { port: 80 },
  config_schema: { host: { type: "string", required: true, label: "IP Address" } },
});
const irOnly = driver({ id: "acme_ir", name: "Acme IR", transport: "bridge", config_schema: {} });

describe("carryOnDriverChange", () => {
  it("keeps the IP address and the login, and takes the new driver's port", () => {
    const form = { host: "10.0.0.5", port: "23", password: "s3cret", transport: "tcp" };
    expect(carryOnDriverChange(form, "network", widget, widgetPro)).toEqual({
      host: "10.0.0.5",
      port: "4352",
      baudrate: "19200",
      password: "s3cret",
    });
  });

  it("keeps a serial device's port and line settings when the new driver speaks serial", () => {
    const form = { transport: "serial", port: "/dev/ttyUSB0", usb_serial: "A1B2", baudrate: "9600", parity: "E" };
    expect(carryOnDriverChange(form, "serial", widget, widgetPro)).toEqual({
      transport: "serial",
      port: "/dev/ttyUSB0",
      usb_serial: "A1B2",
      baudrate: "9600",
      parity: "E",
    });
  });

  it("keeps a bridge binding between two serial drivers, never into an IR one", () => {
    const form = { bridge: "itach_1", bridge_port: "serial:1", baudrate: "9600" };
    expect(carryOnDriverChange(form, "bridge", widget, widgetPro)).toEqual({
      bridge: "itach_1",
      bridge_port: "serial:1",
      baudrate: "9600",
    });
    expect(carryOnDriverChange(form, "bridge", widget, irOnly)).toEqual({});
  });

  it("keeps nothing of a connection the new driver does not offer", () => {
    const form = { transport: "serial", port: "COM3", baudrate: "9600" };
    expect(carryOnDriverChange(form, "serial", widget, networkOnly)).toEqual({ port: "80" });
  });
});

describe("Edit Device saves what its form shows", () => {
  function open(device: DeviceConfig, connection: Record<string, unknown>) {
    useProjectStore.setState({
      project: { devices: [device], connections: { [device.id]: connection } } as never,
      load: vi.fn(() => Promise.resolve(true)),
    });
    render(<EditDeviceDialog device={device} onClose={() => {}} onSaved={() => {}} />);
  }

  async function pickDriver(name: string) {
    await userEvent.click(screen.getByPlaceholderText("Search drivers..."));
    await userEvent.click(await screen.findByText(name));
  }

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listDrivers).mockResolvedValue([widget, widgetPro, networkOnly, irOnly]);
  });

  it("keeps the IP address when another driver is picked", async () => {
    const device = { id: "w1", driver: "acme_widget", name: "W1", config: {} };
    open(device as DeviceConfig, { host: "10.0.0.5", port: 23 });
    await waitFor(() => expect(screen.getByPlaceholderText("192.168.1.100")).toHaveValue("10.0.0.5"));

    await pickDriver("Acme Widget Pro");
    expect(screen.getByPlaceholderText("192.168.1.100")).toHaveValue("10.0.0.5");
    await userEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    expect(screen.queryByText(/is required\./)).toBeNull();
    const sent = vi.mocked(api.updateDevice).mock.calls[0][1];
    expect(sent.driver).toBe("acme_widget_pro");
    expect(sent.config).toMatchObject({ host: "10.0.0.5", port: 4352 });
  });

  it("brings back the saved settings when the device's own driver is picked again", async () => {
    const device = { id: "w1", driver: "acme_widget", name: "W1", config: {} };
    open(device as DeviceConfig, { host: "10.0.0.5", port: 2323 });
    await waitFor(() => expect(screen.getByPlaceholderText("192.168.1.100")).toHaveValue("10.0.0.5"));
    await pickDriver("Acme Net");
    await pickDriver("Acme Widget");
    expect(screen.getByDisplayValue("2323")).toBeInTheDocument();
  });

  it("removes the bridge binding when the device is moved to the network", async () => {
    const device = { id: "w1", driver: "acme_widget", name: "W1", config: {} };
    open(device as DeviceConfig, { bridge: "itach_1", bridge_port: "serial:1", baudrate: 9600 });
    await userEvent.click(await screen.findByRole("button", { name: "Network (IP)" }));
    await userEvent.type(screen.getByPlaceholderText("192.168.1.100"), "10.0.0.9");
    await userEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    const sent = vi.mocked(api.updateDevice).mock.calls[0][1];
    expect(sent.config).toMatchObject({
      host: "10.0.0.9", bridge: null, bridge_port: null, baudrate: null,
    });
  });

  it("starts a serial connection at the driver's own baud rate", async () => {
    const device = { id: "w1", driver: "acme_widget_pro", name: "W1", config: {} };
    open(device as DeviceConfig, { host: "10.0.0.5", port: 4352 });
    await userEvent.click(await screen.findByRole("button", { name: "Direct serial" }));
    expect(screen.getByDisplayValue("19200")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Network (IP)" }));
    await userEvent.click(screen.getByRole("button", { name: "Direct serial" }));
    expect(screen.getByDisplayValue("19200")).toBeInTheDocument();
    expect(screen.queryByDisplayValue("9600")).toBeNull();
  });

  it("shows the driver's baud rate for a serial device saved without one", async () => {
    const device = { id: "w1", driver: "acme_widget_pro", name: "W1", config: {} };
    open(device as DeviceConfig, { transport: "serial", port: "COM3" });
    expect(await screen.findByDisplayValue("19200")).toBeInTheDocument();
  });

  it("removes a connection setting the form cleared", async () => {
    const device = { id: "w1", driver: "acme_widget", name: "W1", config: {} };
    open(device as DeviceConfig, { host: "10.0.0.5", port: 2323 });
    await waitFor(() => expect(screen.getByPlaceholderText("192.168.1.100")).toHaveValue("10.0.0.5"));
    await userEvent.clear(screen.getByDisplayValue("2323"));
    await userEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    const sent = vi.mocked(api.updateDevice).mock.calls[0][1];
    expect(sent.config).toMatchObject({ host: "10.0.0.5", port: null });
  });
});

// The server's driver list adds this field to every driver that connects over
// SSH (openavc/drivers/registry.py config_schema_of); the form draws it like
// any other schema field.
const sshSwitch = driver({
  id: "acme_ssh_switch",
  name: "Acme SSH Switch",
  transport: "ssh",
  default_config: { port: 22, username: "admin" },
  config_schema: {
    host: { type: "string", required: true, label: "IP Address" },
    username: { type: "string", default: "admin", label: "Username" },
    extra_ssh_options: {
      type: "text",
      label: "SSH options",
      description:
        "Further OpenSSH settings for this device, one per line as Key=Value, " +
        "such as Ciphers=+aes128-cbc. Most devices need none.",
      advanced: true,
    },
  },
});

describe("Edit Device: SSH options", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listDrivers).mockResolvedValue([sshSwitch]);
  });

  function open(config: Record<string, unknown>) {
    const device = { id: "s1", driver: "acme_ssh_switch", name: "S1", config } as DeviceConfig;
    useProjectStore.setState({
      project: { devices: [device], connections: { s1: { host: "10.0.0.7", username: "admin" } } } as never,
      load: vi.fn(() => Promise.resolve(true)),
    });
    render(<EditDeviceDialog device={device} onClose={() => {}} onSaved={() => {}} />);
  }

  it("is a box under Advanced, one option per line, saved as typed", async () => {
    open({});
    await userEvent.click(await screen.findByText("Advanced (1)"));
    const box = screen.getByLabelText("SSH options");
    expect(box.tagName).toBe("TEXTAREA");
    await userEvent.type(box, "Ciphers=+aes128-cbc,3des-cbc{enter}MACs=+hmac-md5");
    await userEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    const sent = vi.mocked(api.updateDevice).mock.calls[0][1];
    expect(sent.config).toMatchObject({
      host: "10.0.0.7",
      extra_ssh_options: "Ciphers=+aes128-cbc,3des-cbc\nMACs=+hmac-md5",
    });
  });

  it("opens with what the device holds, and a cleared box saves nothing", async () => {
    open({ extra_ssh_options: "MACs=+hmac-md5" });
    await userEvent.click(await screen.findByText("Advanced (1)"));
    const box = screen.getByLabelText("SSH options");
    expect(box).toHaveValue("MACs=+hmac-md5");
    await userEvent.clear(box);
    await userEvent.click(screen.getByRole("button", { name: "Save Changes" }));

    const sent = vi.mocked(api.updateDevice).mock.calls[0][1];
    expect(sent.config).not.toHaveProperty("extra_ssh_options");
  });
});

// A setting a driver update added is missing from a device saved before it.
// The device runs at the driver's default, and the form says so without
// saving it.
const lamp = driver({
  id: "acme_lamp",
  name: "Acme Lamp",
  transport: "tcp",
  default_config: { port: 23, read_on_connect: true },
  config_schema: {
    host: { type: "string", required: true, label: "IP Address" },
    read_on_connect: { type: "boolean", default: true, label: "Read Levels on Connect" },
    curve: { type: "enum", values: ["linear", "audio"], default: "audio", label: "Fade Curve" },
  },
});

describe("Edit Device: a setting with nothing saved", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.listDrivers).mockResolvedValue([lamp]);
  });

  function open(config: Record<string, unknown>) {
    const device = { id: "l1", driver: "acme_lamp", name: "L1", config } as DeviceConfig;
    useProjectStore.setState({
      project: { devices: [device], connections: { l1: { host: "10.0.0.8", port: 23 } } } as never,
      load: vi.fn(() => Promise.resolve(true)),
    });
    render(<EditDeviceDialog device={device} onClose={() => {}} onSaved={() => {}} />);
  }

  async function save() {
    await userEvent.click(screen.getByRole("button", { name: "Save Changes" }));
    return vi.mocked(api.updateDevice).mock.calls[0][1];
  }

  it("shows the driver's default for a switch and a list, and saving leaves them unsaved", async () => {
    open({});
    const toggle = await screen.findByLabelText("Read Levels on Connect");
    expect(toggle).toHaveTextContent("Yes");
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Fade Curve")).toHaveValue("audio");

    const sent = await save();
    expect(sent.config).not.toHaveProperty("read_on_connect");
    expect(sent.config).not.toHaveProperty("curve");
  });

  it("turns a default-on switch off with one click", async () => {
    open({});
    const toggle = await screen.findByLabelText("Read Levels on Connect");
    await userEvent.click(toggle);
    expect(toggle).toHaveTextContent("No");

    const sent = await save();
    expect(sent.config).toMatchObject({ read_on_connect: false });
  });

  it("shows what the device has saved over the default", async () => {
    open({ read_on_connect: false, curve: "linear" });
    expect(await screen.findByLabelText("Read Levels on Connect")).toHaveTextContent("No");
    expect(screen.getByLabelText("Fade Curve")).toHaveValue("linear");
  });
});
