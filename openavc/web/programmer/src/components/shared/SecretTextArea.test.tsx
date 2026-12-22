import { describe, it, expect, vi, beforeEach } from "vitest";
import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// A secret field a driver or plugin declares as multi-line text keeps its line
// breaks from the box to the save, on every screen that asks for one. A
// password input drops them. A secret of one line keeps its password input.

const mocks = vi.hoisted(() => ({
  updateDevice: vi.fn(async (_id: string, _body: { config?: Record<string, unknown> }) => ({})),
  saveDeviceLogins: vi.fn(async (_id: string, _logins: Record<string, string>) => {}),
  setAuditConnection: vi.fn(),
  testDriverCommand: vi.fn(async (..._args: unknown[]) => ({ sent: "x", received: [], state_changes: {} })),
  drivers: [] as unknown[],
}));

vi.mock("../../api/restClient", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/restClient")>()),
  updateDevice: mocks.updateDevice,
  listDrivers: async () => mocks.drivers,
  checkConnectionConflict: async () => ({ conflicts: [] }),
  dryRunDriverCommand: () => new Promise(() => {}),
  testDriverCommand: mocks.testDriverCommand,
}));
vi.mock("../../api/driverClient", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/driverClient")>()),
  listDrivers: async () => mocks.drivers,
}));
vi.mock("../../api/auditClient", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/auditClient")>()),
  getAuditSavedSettings: async () => ({ devices: [] }),
  setAuditConnection: mocks.setAuditConnection,
}));
vi.mock("../../store/projectStore", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../store/projectStore")>()),
  syncDeviceConfig: async () => {},
  syncDeviceFromServer: async () => {},
}));
vi.mock("../../views/devices/deviceLogins", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../views/devices/deviceLogins")>()),
  saveDeviceLogins: mocks.saveDeviceLogins,
}));

import type { AuditSessionState } from "../../api/auditClient";
import type { DriverInfo, SchemaField } from "../../api/types";
import { useAuditStore } from "../../store/auditStore";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";
import { useProjectStore } from "../../store/projectStore";
import { ConnectionStep } from "../../views/devices/audit/steps/ConnectionStep";
import { ConfigFieldInputs } from "../../views/devices/DeviceDialogs";
import { SAVED_LOGIN } from "../../views/devices/deviceLogins";
import { NeedsLoginBanner } from "../../views/devices/NeedsLoginBanner";
import { LiveTestPanel } from "../driver-builder/LiveTestPanel";
import { SchemaFormRenderer } from "../plugins/PluginConfigForm";
import { SetupField } from "./optionRowUi";
import { SecretTextArea } from "./SecretTextArea";

const KEY = "-----BEGIN-----\nfirst\n\n  second\n-----END-----";
const FIELDS = {
  client_key: { type: "text", secret: true, label: "Client Key" },
  pin: { type: "string", secret: true, label: "PIN" },
  notes: { type: "text", label: "Notes" },
};
const DRIVER = {
  id: "acme_widget", name: "Acme Widget", transport: "tcp", commands: {}, default_config: {}, config_schema: FIELDS,
} as unknown as DriverInfo;

async function pasteInto(label: string, text = KEY): Promise<void> {
  await userEvent.click(await screen.findByLabelText(label));
  await userEvent.paste(text);
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.drivers = [DRIVER];
  useProjectStore.setState({
    project: { devices: [{ id: "widget", driver: "acme_widget", name: "Widget", config: {} }], connections: {} } as never,
  });
});

describe("Add and Edit Device", () => {
  let held: Record<string, string>;
  function Form({ start = {}, waiting }: { start?: Record<string, string>; waiting?: ReadonlySet<string> }) {
    const [values, setValues] = useState(start);
    held = values;
    return (
      <ConfigFieldInputs
        configKeys={["client_key", "pin", "notes"]}
        driverInfo={DRIVER}
        configValues={values}
        setConfigValues={setValues}
        waiting={waiting}
      />
    );
  }

  it("keeps the lines of a multi-line secret, and one line for the others", async () => {
    render(<Form />);
    await pasteInto("Client Key");
    expect(held.client_key).toBe(KEY);
    expect(screen.getByLabelText("PIN")).toHaveAttribute("type", "password");
    // Multi-line text that is not a secret is not hidden.
    fireEvent.change(screen.getByLabelText("Notes"), { target: { value: KEY } });
    expect(screen.getByLabelText("Notes")).not.toHaveAttribute("data-lpignore");
  });

  it("keeps the lines of a saved one being changed, and of one this system waits for", async () => {
    const { unmount } = render(<Form start={{ client_key: SAVED_LOGIN }} />);
    expect(screen.queryByLabelText("Client Key")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Change Client Key" }));
    await pasteInto("Client Key");
    expect(held.client_key).toBe(KEY);
    unmount();

    render(<Form start={{ client_key: SAVED_LOGIN }} waiting={new Set(["client_key"])} />);
    expect(screen.getByLabelText("Client Key")).toHaveValue("");
    await pasteInto("Client Key");
    expect(held.client_key).toBe(KEY);
  });
});

it("the Needs login banner sends it as pasted", async () => {
  render(
    <NeedsLoginBanner
      deviceId="widget"
      fields={["client_key", "pin"]}
      driverInfo={DRIVER as unknown as Record<string, unknown>}
      onSaved={() => {}}
    />,
  );
  expect(screen.getByLabelText("PIN")).toHaveAttribute("type", "password");
  await pasteInto("Client Key");
  await userEvent.click(screen.getByRole("button", { name: "Save login" }));
  expect(mocks.saveDeviceLogins).toHaveBeenCalledWith("widget", { client_key: KEY });
});

it.each([["client_key", "Client Key"], ["notes", "Notes"]])(
  "a source's missing setting saves %s as pasted",
  async (field, label) => {
    render(<SetupField device="widget" field={field} />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeEnabled());
    await pasteInto(label);
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(mocks.updateDevice).toHaveBeenCalled());
    expect(mocks.updateDevice.mock.calls[0][1].config?.[field]).toBe(KEY);
  },
);

it("the Device Audit connects with it as pasted", async () => {
  const session = {
    session_id: "s1", status: "active", target: { address: "192.0.2.10" },
    runs: [{ index: 0, choice: { driver_id: "acme_widget", identity: { name: "Acme Widget" } } }],
  } as unknown as AuditSessionState;
  mocks.setAuditConnection.mockResolvedValue({ session });
  useAuditStore.setState({ session });
  render(<ConnectionStep />);
  await pasteInto("Client Key");
  await userEvent.click(screen.getByRole("button", { name: "Save and show what connecting sends" }));
  await waitFor(() => expect(mocks.setAuditConnection).toHaveBeenCalled());
  expect(mocks.setAuditConnection.mock.calls[0][1].client_key).toBe(KEY);
  useAuditStore.setState({ session: null });
});

describe("a plugin's settings", () => {
  const schema = { client_key: FIELDS.client_key } as unknown as Record<string, SchemaField>;

  it("save it as pasted with its own Save", async () => {
    const onSaveLogin = vi.fn(async () => true as boolean | void);
    render(<SchemaFormRenderer schema={schema} values={{}} onChange={() => {}} needsLogin={[]} onSaveLogin={onSaveLogin} />);
    await pasteInto("Client Key");
    await userEvent.click(screen.getByRole("button", { name: "Save Client Key" }));
    expect(onSaveLogin).toHaveBeenCalledWith(["client_key"], KEY);
  });

  it("hold it as pasted in a form with one Save", async () => {
    const onChange = vi.fn();
    render(<SchemaFormRenderer schema={schema} values={{}} onChange={onChange} />);
    await pasteInto("Client Key");
    expect(onChange).toHaveBeenLastCalledWith("client_key", KEY);
  });
});

it("the Driver Builder's Live Test hides it and sends it as pasted", async () => {
  const draft = {
    id: "acme_widget", name: "Acme Widget", manufacturer: "Acme", category: "utility", version: "1.0.0",
    transport: "tcp", delimiter: "\\r", default_config: { port: 4352 }, config_schema: FIELDS,
    state_variables: {}, responses: [], commands: {},
  } as unknown as DriverDraft;
  render(<LiveTestPanel draft={draft} />);
  const box = screen.getByPlaceholderText("client_key");
  expect(box).toHaveAttribute("data-lpignore", "true");
  expect(screen.getByPlaceholderText("pin")).toHaveAttribute("type", "password");
  await userEvent.click(box);
  await userEvent.paste(KEY);
  expect(box).toHaveValue(KEY);
});

describe("the box itself", () => {
  it("is hidden once it holds something, and gives nothing to a copy, a cut or a drag", () => {
    const { rerender } = render(<SecretTextArea aria-label="Key" value="" readOnly placeholder="Paste the key" />);
    const box = screen.getByLabelText("Key");
    expect(box.style.color).toBe("");
    rerender(<SecretTextArea aria-label="Key" value={KEY} readOnly />);
    // jsdom draws no dots, so this is the browser that cannot: no text at all.
    expect(box.style.color).toBe("transparent");
    // fireEvent answers false when the page kept the event from happening.
    expect([fireEvent.copy(box), fireEvent.cut(box), fireEvent.dragStart(box)]).toEqual([false, false, false]);
    expect(box).toHaveAttribute("spellcheck", "false");
  });
});
