import { describe, it, expect, vi } from "vitest";

// Retry installs a plugin's dependencies again and nothing else; both lists
// are read again so the notice goes, or stays, as the server now says.

vi.mock("../api/restClient", () => ({
  retryPluginDependencies: vi.fn(),
  listPlugins: vi.fn(async () => []),
  listInstalledPlugins: vi.fn(async () => ({ plugins: [] })),
}));
vi.mock("./toastStore", () => ({ showError: vi.fn() }));
vi.mock("./projectStore", () => ({
  useProjectStore: { getState: () => ({ load: vi.fn(async () => {}) }) },
}));

import * as api from "../api/restClient";
import { usePluginStore } from "./pluginStore";

describe("retrying a plugin's dependencies", () => {
  it("asks the server and reads both lists again", async () => {
    vi.mocked(api.retryPluginDependencies).mockResolvedValueOnce({ status: "installed", plugin_id: "acme_widget" });

    await usePluginStore.getState().retryDependencies("acme_widget");

    expect(api.retryPluginDependencies).toHaveBeenCalledWith("acme_widget");
    expect(api.listPlugins).toHaveBeenCalled();
    expect(api.listInstalledPlugins).toHaveBeenCalled();
    expect(usePluginStore.getState().installingIds.has("acme_widget")).toBe(false);
  });

  it("passes on a refusal", async () => {
    vi.mocked(api.retryPluginDependencies).mockRejectedValueOnce(new Error("Plugin 'acme_widget' is not installed"));

    await expect(usePluginStore.getState().retryDependencies("acme_widget")).rejects.toThrow("is not installed");
    expect(usePluginStore.getState().installingIds.has("acme_widget")).toBe(false);
  });
});
