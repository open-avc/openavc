import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// What the Device Setup dialog writes for a value: the value the server takes
// for the same text, checked before anything is written, and for a Yes / No
// or a choice the one the list shows.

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

const INPUT_COUNT = { input_count: { type: "integer", label: "Input Count", setup: true } };

describe("DeviceSettingsSetupDialog: a whole number", () => {
  it("refuses a fraction and writes nothing", async () => {
    showDialog(INPUT_COUNT);
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "1.5" } });
    apply();
    expect(await screen.findByText("Enter a whole number.")).toBeTruthy();
    expect(screen.getByText("Fix the highlighted values before continuing.")).toBeTruthy();
    expect(mocks.setDeviceSetting).not.toHaveBeenCalled();
  });

  it("writes 1e3 as a thousand, as the device page and the server read it", async () => {
    const onClose = showDialog(INPUT_COUNT);
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "1e3" } });
    apply();
    await waitFor(() => expect(mocks.setDeviceSetting).toHaveBeenCalledWith(DEVICE_ID, "input_count", 1000));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
});

describe("DeviceSettingsSetupDialog: other values", () => {
  it("gives a float a number box and writes it as a number", async () => {
    showDialog({ gain: { type: "float", label: "Gain", setup: true, default: 1.5 } });
    fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "2.25" } });
    apply();
    await waitFor(() => expect(mocks.setDeviceSetting).toHaveBeenCalledWith(DEVICE_ID, "gain", 2.25));
  });

  it("holds text to its whole format", async () => {
    showDialog({ room_code: { type: "string", label: "Room Code", setup: true, regex: "\\d+" } });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "abc123" } });
    apply();
    expect(await screen.findByText("Doesn't match the required format (\\d+).")).toBeTruthy();
    expect(mocks.setDeviceSetting).not.toHaveBeenCalled();
  });

  it("writes text trimmed, as the server keeps it", async () => {
    showDialog({ room_name: { type: "string", label: "Room Name", setup: true } });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "  Lecture Hall " } });
    apply();
    await waitFor(() => expect(mocks.setDeviceSetting).toHaveBeenCalledWith(DEVICE_ID, "room_name", "Lecture Hall"));
  });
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
