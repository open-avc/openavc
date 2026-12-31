import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CommunityDriver, DriverDefinition, InstalledDriver } from "../api/types";

// A driver's collections go where the driver goes: into a copy of it, into a
// ZIP and out of one, and in from the library, with what became of them said.

const api = vi.hoisted(() => ({
  listDriverDefinitions: vi.fn(), listDrivers: vi.fn(), listInstalledDrivers: vi.fn(), createDriverDefinition: vi.fn(),
  importDriverBundle: vi.fn(), downloadDriverBundle: vi.fn(), installCommunityDriver: vi.fn(), updateCommunityDriver: vi.fn(),
}));
vi.mock("../api/restClient", () => api);

import { ApiError } from "../api/errors";
import { useDriverBuilderStore } from "./driverBuilderStore";
import { useToastStore } from "./toastStore";

const AMP = { id: "acme_amp", name: "Acme Amp", transport: "tcp", source: "user", default_config: {}, config_schema: {}, commands: {} } as unknown as DriverDefinition;
const STAYED = { stayed: ["Level"], problem: "", new: ["Mute", "Power"] };
const store = () => useDriverBuilderStore.getState();
const said = () => useToastStore.getState().toasts.map((toast) => toast.message);

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  api.listDriverDefinitions.mockResolvedValue([AMP]);
  api.listDrivers.mockResolvedValue([{ id: AMP.id, name: AMP.name }]);
  api.listInstalledDrivers.mockResolvedValue([]);
  useDriverBuilderStore.setState({
    definitions: [AMP], registeredDrivers: [], selectedId: null, dirty: false, installedDrivers: [{ id: AMP.id, name: AMP.name } as InstalledDriver],
    communityDrivers: [{ id: AMP.id, name: AMP.name } as CommunityDriver], updatingDriverIds: new Set(),
  });
  useToastStore.setState({ toasts: [] });
});

describe("a driver with collections", () => {
  it("is copied with them", async () => {
    await store().duplicateDriver(AMP.id);
    expect(api.createDriverDefinition).toHaveBeenCalledWith(expect.objectContaining({ id: "acme_amp_copy" }), "acme_amp");
  });

  it("is exported as a ZIP when they go with it", async () => {
    await store().exportDriver(AMP.id, true);
    expect(api.downloadDriverBundle).toHaveBeenCalledWith(AMP.id);
  });

  it("is imported from a ZIP and opened, saying which of yours were kept", async () => {
    api.importDriverBundle.mockResolvedValue({ status: "uploaded", driver_id: AMP.id, activated_devices: [], collections: STAYED });
    await store().importZip(new File([], "acme_amp.zip"));
    expect(store().selectedId).toBe(AMP.id);
    expect(said()).toEqual(['Imported driver "Acme Amp" with the collections Mute, Power', expect.stringMatching(/^You changed Level, so yours was kept/)]);
  });

  it("says why a ZIP was not imported", async () => {
    api.importDriverBundle.mockRejectedValue(new ApiError(422, JSON.stringify({ detail: "It has no driver in it." })));
    await store().importZip(new File([], "acme_amp.zip"));
    expect(said()).toEqual(["acme_amp.zip was not imported: It has no driver in it."]);
  });

  it.each([
    ["install", () => store().installDriver(AMP.id, "https://x/acme_amp.avcdriver")],
    ["update", () => store().updateDriver(AMP.id, "https://x/acme_amp.avcdriver")],
  ])("says on an %s why they did not come", async (_what, go) => {
    const collections = { stayed: [], problem: "The driver's collections could not be downloaded." };
    api.installCommunityDriver.mockResolvedValue({ status: "installed", collections });
    api.updateCommunityDriver.mockResolvedValue({ status: "updated", collections });
    await go();
    expect(said()).toEqual(["Acme Amp: The driver's collections could not be downloaded."]);
  });
});
