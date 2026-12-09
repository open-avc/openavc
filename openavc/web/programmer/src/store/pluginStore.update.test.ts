import { describe, it, expect, vi, beforeEach } from "vitest";

// An update that was not kept answers with the sentence for what became of
// both versions; the screen shows that sentence as the update's error. One
// that left the plugin turned off changed the project on the server, so the
// project is read again.

vi.mock("../api/restClient", () => ({
  updatePlugin: vi.fn(),
  listPlugins: vi.fn(async () => []),
  listPluginUpdates: vi.fn(async () => ({ updates: [], error: null })),
  listInstalledPlugins: vi.fn(async () => ({ plugins: [] })),
  getPluginExtensions: vi.fn(async () => ({})),
}));
vi.mock("./toastStore", () => ({ showError: vi.fn() }));
const projectLoad = vi.fn(async () => {});
vi.mock("./projectStore", () => ({
  useProjectStore: { getState: () => ({ load: projectLoad }) },
}));

import * as api from "../api/restClient";
import { usePluginStore } from "./pluginStore";

const URL = "https://raw.githubusercontent.com/open-avc/openavc-plugins/main/utility/acme_widget";

describe("updating a plugin", () => {
  beforeEach(() => {
    projectLoad.mockClear();
  });

  it("shows the server's sentence when the new version was not kept", async () => {
    const sentence =
      "The new version did not start: Acme Widget 2.0 could not reach its controller. " +
      "The previous version is running again.";
    vi.mocked(api.updatePlugin).mockResolvedValueOnce({
      status: "update_failed", error: sentence, rolled_back: true, restarted: true, turned_off: false,
    });

    const error = await usePluginStore.getState().updateCatalogPlugin("acme_widget", URL).catch((e: Error) => e);
    expect((error as Error).message).toBe(sentence);
    expect(projectLoad).not.toHaveBeenCalled();
    expect(usePluginStore.getState().installingIds.has("acme_widget")).toBe(false);
  });

  it("reads the project again when neither version started", async () => {
    vi.mocked(api.updatePlugin).mockResolvedValueOnce({
      status: "update_failed",
      error: "The new version did not start: a. The previous version is back but did not start either: b. " +
        "The plugin is turned off in the project.",
      rolled_back: true, restarted: false, turned_off: true,
    });

    await expect(usePluginStore.getState().updateCatalogPlugin("acme_widget", URL)).rejects.toThrow(
      "The plugin is turned off in the project.",
    );
    expect(projectLoad).toHaveBeenCalledTimes(1);
  });

  it("says nothing when the new version is kept", async () => {
    vi.mocked(api.updatePlugin).mockResolvedValueOnce({ status: "installed", restarted: true });

    await expect(usePluginStore.getState().updateCatalogPlugin("acme_widget", URL)).resolves.toBeUndefined();
    expect(projectLoad).not.toHaveBeenCalled();
  });
});

describe("the updates both screens offer", () => {
  const offered = {
    plugin_id: "acme_widget", name: "Acme Widget", catalog: "community", installed_version: "1.0.0",
    version: "2.0.0", file_url: URL,
  };

  it("are read again once an update is kept, so a finished one is no longer offered", async () => {
    usePluginStore.setState({ updates: [offered] });
    vi.mocked(api.updatePlugin).mockResolvedValueOnce({ status: "installed", restarted: true });
    vi.mocked(api.listPluginUpdates).mockResolvedValueOnce({ updates: [], error: null });

    await usePluginStore.getState().updateCatalogPlugin("acme_widget", URL);

    expect(usePluginStore.getState().updates).toEqual([]);
  });

  it("are kept as they were when they could not be read", async () => {
    usePluginStore.setState({ updates: [offered] });
    vi.mocked(api.listPluginUpdates).mockRejectedValueOnce(new Error("offline"));

    await usePluginStore.getState().loadUpdates();

    expect(usePluginStore.getState().updates).toEqual([offered]);
  });
});
