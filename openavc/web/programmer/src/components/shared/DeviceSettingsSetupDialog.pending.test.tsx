import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// A setting written for a device that is not connected yet is queued by the
// server's setting door, which answers that it queued it and saves the queue
// into the project: the device page reads what is waiting from the server.
// The dialog shows the answer, brings a clean tab to the server's project and
// revision, or its next save is refused as another session's, and copies no
// queue into a tab with unsaved edits, which keeps them.

const mocks = vi.hoisted(() => ({
  setDeviceSetting: vi.fn(),
  getProject: vi.fn(),
}));

vi.mock("../../api/restClient", () => ({
  setDeviceSetting: mocks.setDeviceSetting,
  getProject: mocks.getProject,
}));

import { ApiError } from "../../api/errors";
import type { DriverInfo, ProjectConfig } from "../../api/types";
import { useProjectStore } from "../../store/projectStore";
import { DeviceSettingsSetupDialog } from "./DeviceSettingsSetupDialog";

const DEVICE_ID = "acme_matrix_1";

const driverInfo = {
  id: "acme_matrix",
  name: "Acme Matrix",
  device_settings: {
    high_density: {
      type: "boolean",
      label: "High Density",
      help: "Packs more outputs onto each card.",
      setup: true,
      default: false,
    },
  },
} as unknown as DriverInfo;

function project(pending: Record<string, unknown>, macros: unknown[] = []): ProjectConfig {
  return {
    project: { id: "p", name: "P" },
    devices: [{ id: DEVICE_ID, driver: "acme_matrix", name: "Acme Matrix", config: {}, pending_settings: pending }],
    connections: {},
    macros,
  } as unknown as ProjectConfig;
}

function seedStore(over: Record<string, unknown> = {}) {
  useProjectStore.setState({
    project: project({}),
    dirty: false,
    saving: false,
    revision: "r1",
    etag: '"r1"',
    ...over,
  });
}

async function applyHighDensityYes() {
  const user = userEvent.setup();
  render(
    <DeviceSettingsSetupDialog
      deviceId={DEVICE_ID}
      driverInfo={driverInfo}
      existingDeviceIds={[DEVICE_ID]}
      onClose={vi.fn()}
    />,
  );
  await user.selectOptions(screen.getByRole("combobox"), "true");
  await user.click(screen.getByRole("button", { name: "Apply Settings" }));
  await waitFor(() => expect(mocks.setDeviceSetting).toHaveBeenCalled());
}

/** The setting door's answer for a device that is away: queued. */
async function queuedAnswer(_device: string, key: string, value: unknown) {
  if (key === "admin_pin") {
    throw new ApiError(400, JSON.stringify({
      detail: "Admin PIN is a login. Enter it on the device's page while the device is online",
      code: "login_not_queued",
    }));
  }
  return { success: true, device_id: DEVICE_ID, key, value, queued: true };
}

beforeEach(() => {
  mocks.setDeviceSetting.mockReset().mockImplementation(queuedAnswer);
  mocks.getProject.mockReset().mockResolvedValue({
    ...project({ high_density: true }),
    _etag: '"r2"',
  });
});

describe("DeviceSettingsSetupDialog: settings queued for a device not connected yet", () => {
  it("writes them through the setting door, says they are queued, and brings a clean tab to the server's revision", async () => {
    seedStore();
    await applyHighDensityYes();
    expect(mocks.setDeviceSetting).toHaveBeenCalledWith(DEVICE_ID, "high_density", true);
    expect(await screen.findByText("Queued: sent when the device reconnects")).toBeTruthy();
    await waitFor(() => expect(useProjectStore.getState().revision).toBe("r2"));
    expect(useProjectStore.getState().dirty).toBe(false);
  });

  it("says Saved for a setting the device took, and leaves the tab alone", async () => {
    seedStore();
    mocks.setDeviceSetting.mockResolvedValue({ success: true, device_id: DEVICE_ID, key: "high_density", value: true, queued: false });
    await applyHighDensityYes();
    expect(await screen.findByText("Saved")).toBeTruthy();
    expect(mocks.getProject).not.toHaveBeenCalled();
  });

  it("names the failure of a setting that was neither sent nor queued", async () => {
    seedStore();
    mocks.setDeviceSetting.mockRejectedValue(
      new ApiError(500, JSON.stringify({ detail: "The project could not be saved." })),
    );
    await applyHighDensityYes();
    expect(await screen.findByText("The project could not be saved.")).toBeTruthy();
    expect(screen.getByText("Some settings failed to save. You can retry or skip.")).toBeTruthy();
  });

  it("copies no queue into a tab with unsaved edits, which keeps them", async () => {
    const unsaved = { id: "m1", name: "New Macro", steps: [] };
    seedStore({ project: project({}, [unsaved]), dirty: true });
    await applyHighDensityYes();
    await screen.findByText(/Queued/);
    await waitFor(() => expect(mocks.getProject).toHaveBeenCalled());
    const device = useProjectStore.getState().project?.devices.find((d) => d.id === DEVICE_ID);
    expect(device?.pending_settings).toEqual({});
    expect(useProjectStore.getState().project?.macros).toEqual([unsaved]);
    expect(useProjectStore.getState().revision).toBe("r1");
  });
});

// A setting the driver marks secret is a login: the queue is saved with the
// project, so the server never queues one. The dialog queues the device's other
// settings and says where the login is entered.
const lockInfo = {
  id: "acme_lock",
  name: "Acme Lock",
  device_settings: {
    high_density: { type: "boolean", label: "High Density", setup: true, default: false },
    admin_pin: { type: "string", label: "Admin PIN", secret: true, setup: true },
  },
} as unknown as DriverInfo;

async function applyToLock(onClose = vi.fn()) {
  const user = userEvent.setup();
  const { container } = render(
    <DeviceSettingsSetupDialog
      deviceId={DEVICE_ID}
      driverInfo={lockInfo}
      existingDeviceIds={[DEVICE_ID]}
      onClose={onClose}
    />,
  );
  await user.selectOptions(screen.getByRole("combobox"), "true");
  await user.type(container.querySelector('input[type="password"]') as HTMLInputElement, "4821");
  await user.click(screen.getByRole("button", { name: "Apply Settings" }));
  return onClose;
}

describe("DeviceSettingsSetupDialog: a login for a device not connected yet", () => {
  it("queues the other settings and not the login, and says where to enter it", async () => {
    seedStore();
    const onClose = await applyToLock();
    expect(
      await screen.findByText("Not queued: enter it on the device's page once the device is online."),
    ).toBeTruthy();
    expect(screen.getByText("Queued: sent when the device reconnects")).toBeTruthy();
    expect(screen.queryByText(/Some settings failed/)).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
  });

  it("says Saved beside the login when the device took the other setting", async () => {
    seedStore();
    mocks.setDeviceSetting.mockImplementation(async (device: string, key: string, value: unknown) =>
      key === "admin_pin" ? queuedAnswer(device, key, value) : { success: true, queued: false });
    await applyToLock();
    await screen.findByText("Not queued: enter it on the device's page once the device is online.");
    expect(screen.getByText("Saved")).toBeTruthy();
    expect(mocks.getProject).not.toHaveBeenCalled();
  });
});
