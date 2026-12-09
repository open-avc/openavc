import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// A plugin can't run until its required settings are filled in, a setting
// inside a group included. The plugin's page says which ones are still
// unset, by the labels its settings form shows, from the moment it opens and
// after each autosave, rather than a toast after every keystroke's save.

const plugin = {
  plugin_id: "acme_bridge",
  name: "Acme Bridge",
  version: "1.0.0",
  status: "stopped",
  category: "integration",
  config_schema: {
    host: { type: "string", label: "Host", required: true, placeholder: "broker address" },
    connection: {
      type: "group",
      label: "Connection",
      fields: { region: { type: "string", label: "Region", required: true, placeholder: "region name" } },
    },
  },
};

vi.mock("../api/restClient", () => ({
  listPlugins: vi.fn(async () => [plugin]),
  getPlugin: vi.fn(async () => plugin),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginConfig: vi.fn(),
  updatePluginConfig: vi.fn(),
  browsePluginCatalogs: vi.fn(async () => ({ plugins: [] })),
  listPluginUpdates: vi.fn(async () => ({ updates: [], error: null })),
  listInstalledPlugins: vi.fn(async () => ({ plugins: [] })),
  getPluginDataInfo: vi.fn(async () => null),
}));
vi.mock("../store/projectStore", () => ({
  useProjectStore: Object.assign(
    (selector: (s: unknown) => unknown) => selector({ project: null }),
    { getState: () => ({ load: vi.fn(async () => {}) }) },
  ),
}));

import * as api from "../api/restClient";
import { usePluginStore } from "../store/pluginStore";
import { useToastStore } from "../store/toastStore";
import { PluginsView } from "./PluginsView";

beforeEach(() => {
  useToastStore.setState({ toasts: [] });
  vi.mocked(api.getPluginConfig).mockReset();
  vi.mocked(api.getPluginConfig).mockImplementation(async () => ({
    plugin_id: "acme_bridge",
    config: { connection: {} },
    needs_login: [],
    missing_required: ["connection.region", "host"],
    missing_required_labels: ["Host", "Region"],
  }));
  vi.mocked(api.updatePluginConfig).mockReset();
  usePluginStore.setState({ selectedId: "acme_bridge" });
});

describe("the plugin page and its required settings", () => {
  it("says which required settings are unset when it opens, and keeps up with each save", async () => {
    vi.mocked(api.updatePluginConfig)
      .mockResolvedValueOnce({
        status: "updated",
        applied: "not_running",
        missing_required: ["connection.region"],
        missing_required_labels: ["Region"],
        warning: "Config saved, but required field(s) Region (connection.region) are not set yet.",
      })
      .mockResolvedValueOnce({ status: "updated", applied: "started" });

    render(<PluginsView />);
    expect(await screen.findByText("Needs: Host, Region")).toBeTruthy();

    await userEvent.type(screen.getByPlaceholderText("broker address"), "h");
    expect(await screen.findByText("Needs: Region", {}, { timeout: 3000 })).toBeTruthy();
    // The page says it; no toast after the autosave.
    expect(useToastStore.getState().toasts).toEqual([]);

    await userEvent.type(screen.getByPlaceholderText("region name"), "east");
    await waitFor(() => expect(api.updatePluginConfig).toHaveBeenCalledTimes(2), { timeout: 3000 });
    await waitFor(() => expect(screen.queryByText(/^Needs:/)).toBeNull());
  }, 10000);

  it("says nothing when every required setting is set", async () => {
    vi.mocked(api.getPluginConfig).mockImplementation(async () => ({
      plugin_id: "acme_bridge",
      config: { host: "h", connection: { region: "east" } },
      needs_login: [],
      missing_required: [],
      missing_required_labels: [],
    }));
    render(<PluginsView />);
    expect(await screen.findByDisplayValue("east")).toBeTruthy();
    expect(screen.queryByText(/^Needs:/)).toBeNull();
  });
});
