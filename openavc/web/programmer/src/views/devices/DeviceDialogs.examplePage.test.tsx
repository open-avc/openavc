import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// The page a driver comes with, on the form a device is added with: added once
// the device is saved and everything that follows the form is closed.

const { setup, addCollection, listCollections } = vi.hoisted(() => ({
  setup: { has: false },
  addCollection: vi.fn(),
  listCollections: vi.fn(),
}));
vi.mock("../../api/restClient", () => ({ listDrivers: vi.fn() }));
vi.mock("../../api/collectionsClient", async (orig) => ({ ...(await orig<object>()), listCollections }));
vi.mock("../../store/collectionChanges", async (orig) => ({ ...(await orig<object>()), addCollection }));
vi.mock("../../components/collections/CollectionFace", () => ({ CollectionFace: () => null }));
vi.mock("../../components/shared/DeviceSettingsSetupDialog", () => ({
  DeviceSettingsSetupDialog: ({ onClose }: { onClose: () => void }) => <button onClick={onClose}>Finish setup</button>,
  hasDriverSetupSettings: () => setup.has,
}));

import * as api from "../../api/restClient";
import type { DriverInfo } from "../../api/types";
import { useProjectStore } from "../../store/projectStore";
import { projectOf, summary } from "../../test/collectionFixtures";
import { AddDeviceDialog } from "./DeviceDialogs";

const MIXER = { id: "acme_mixer", name: "Acme Mixer", category: "audio", commands: {}, default_config: {}, config_schema: {} } as unknown as DriverInfo;
const PAGE = summary({ id: "acme_mixer.page", name: "Acme Mixer Example", counts: { ...summary().counts, page: 1, control: 0 } });

let landed: () => void;
const close = vi.fn();
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));

async function pickMixer() {
  await act(async () => { render(<AddDeviceDialog onClose={close} />); });
  await userEvent.click(screen.getByPlaceholderText("Search drivers..."));
  await userEvent.click(await screen.findByText("Acme Mixer"));
}

beforeEach(() => {
  vi.clearAllMocks();
  setup.has = false;
  vi.mocked(api.listDrivers).mockResolvedValue([MIXER]);
  listCollections.mockResolvedValue({
    collections: [], unusable: [], drivers: [{ driver: "acme_mixer", name: "Acme Mixer", can_change: true, changed_here: [], collections: [PAGE], unusable: [] }],
  });
  useProjectStore.setState({
    project: projectOf({ home: [] }), dirty: false, conflictDetected: false, update: vi.fn(),
    save: vi.fn(() => new Promise<void>((resolve) => { landed = resolve; })),
  });
});

describe("the example page on Add Device", () => {
  it("is added for the device once that is saved", async () => {
    await pickMixer();
    await userEvent.click(screen.getByRole("checkbox", { name: "Add this page" }));
    await press("Add Device");
    expect(close).toHaveBeenCalledTimes(1);
    expect(addCollection).not.toHaveBeenCalled();
    landed();
    await waitFor(() => expect(addCollection).toHaveBeenCalledTimes(1));
    expect(addCollection.mock.calls[0]).toEqual([PAGE, { page: "", container: "" }, { answers: { "device:mixer": "audio_1" }, opens: true }]);
  });

  it("waits for the driver's own setup to be closed", async () => {
    setup.has = true;
    await pickMixer();
    await userEvent.click(screen.getByRole("checkbox", { name: "Add this page" }));
    await press("Add Device");
    landed();
    const finish = await screen.findByRole("button", { name: "Finish setup" });
    expect(addCollection).not.toHaveBeenCalled();
    await userEvent.click(finish);
    expect(addCollection).toHaveBeenCalledTimes(1);
  });

  it("is left out unless it is ticked, and a copy of a device is not offered it", async () => {
    await pickMixer();
    await press("Add Device");
    await act(async () => landed());
    expect(addCollection).not.toHaveBeenCalled();
    await act(async () => { render(<AddDeviceDialog onClose={close} prefill={{ id: "a", name: "A", driver: "acme_mixer", config: {} }} />); });
    expect(screen.getAllByText("Example page")).toHaveLength(1);
  });
});
