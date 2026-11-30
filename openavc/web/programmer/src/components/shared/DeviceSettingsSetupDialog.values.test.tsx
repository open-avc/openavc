import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// What the Device Setup dialog writes for a Yes / No or a choice: the one the
// list shows.

const mocks = vi.hoisted(() => ({
  setDeviceSetting: vi.fn(),
  storePendingSettings: vi.fn(),
  getProject: vi.fn(),
}));

vi.mock("../../api/restClient", () => ({
  setDeviceSetting: mocks.setDeviceSetting,
  storePendingSettings: mocks.storePendingSettings,
  getProject: mocks.getProject,
}));

import type { DriverInfo } from "../../api/types";
import { DeviceSettingsSetupDialog } from "./DeviceSettingsSetupDialog";

const DEVICE_ID = "acme_widget_1";

function showDialog(settings: Record<string, unknown>, onClose = vi.fn()) {
  const driverInfo = { id: "acme_widget", name: "Acme Widget", device_settings: settings } as unknown as DriverInfo;
  render(
    <DeviceSettingsSetupDialog
      deviceId={DEVICE_ID}
      driverInfo={driverInfo}
      existingDeviceIds={[DEVICE_ID]}
      onClose={onClose}
    />,
  );
  return onClose;
}

function apply() {
  fireEvent.click(screen.getByRole("button", { name: "Apply Settings" }));
}

beforeEach(() => {
  mocks.setDeviceSetting.mockReset().mockResolvedValue({ success: true });
  mocks.storePendingSettings.mockReset();
  mocks.getProject.mockReset();
});

describe("DeviceSettingsSetupDialog: a list with no default", () => {
  it("shows No for a Yes / No and writes false", async () => {
    showDialog({ eco: { type: "boolean", label: "Eco Mode", setup: true } });
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe("false");
    apply();
    await waitFor(() => expect(mocks.setDeviceSetting).toHaveBeenCalledWith(DEVICE_ID, "eco", false));
  });

  it("shows a Yes / No's default written as a word", async () => {
    showDialog({ eco: { type: "boolean", label: "Eco Mode", setup: true, default: "on" } });
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe("true");
    apply();
    await waitFor(() => expect(mocks.setDeviceSetting).toHaveBeenCalledWith(DEVICE_ID, "eco", true));
  });

  it("writes the choice the list shows", async () => {
    showDialog({
      input: {
        type: "enum", label: "Input", setup: true,
        values: [{ value: "hdmi1", label: "HDMI 1" }, { value: "hdmi2", label: "HDMI 2" }],
      },
    });
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe("hdmi1");
    apply();
    await waitFor(() => expect(mocks.setDeviceSetting).toHaveBeenCalledWith(DEVICE_ID, "input", "hdmi1"));
  });

  it("starts a choice on its default given by label", async () => {
    showDialog({
      input: {
        type: "enum", label: "Input", setup: true, default: "HDMI 2",
        values: [{ value: "hdmi1", label: "HDMI 1" }, { value: "hdmi2", label: "HDMI 2" }],
      },
    });
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe("hdmi2");
  });
});
