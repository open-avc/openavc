import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// An installed plugin's page names the catalog it was installed from, and the
// banner of a plugin the project uses but this system lacks opens Browse,
// where every catalog's plugins are listed.

const installed = {
  plugin_id: "acme_widget", name: "Acme Widget", version: "1.0.0", author: "Acme",
  status: "stopped", category: "utility", installed: true, compatible: true,
};
const absent = { plugin_id: "acme_absent", name: "acme_absent", status: "missing", installed: false };

vi.mock("../api/restClient", () => ({
  listPlugins: vi.fn(async () => [installed, absent]),
  getPlugin: vi.fn(async (id: string) => (id === "acme_widget" ? installed : absent)),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginConfig: vi.fn(async () => ({ plugin_id: "acme_widget", config: {} })),
  browsePluginCatalogs: vi.fn(async () => ({
    plugins: [{
      id: "acme_absent", name: "Acme Absent", catalog: "acme", catalog_name: "Acme",
      file: "utility/acme_absent", file_url: "https://catalog.acme.test/acme/utility/acme_absent",
      format: "directory", category: "utility", version: "1.0.0", author: "Acme", license: "MIT",
      platforms: ["all"], capabilities: [], verified: false, description: "An invented plugin.",
    }],
    catalogs: [{ id: "acme", name: "Acme", description: "Plugins published by Acme.", error: null }],
    error: null,
  })),
  listInstalledPlugins: vi.fn(async () => ({
    plugins: [{
      id: "acme_widget", name: "Acme Widget", version: "1.0.0", source: "community",
      status: "loaded", catalog: "acme", catalog_name: "Acme",
    }],
  })),
  listPluginUpdates: vi.fn(async () => ({ updates: [], error: null })),
  getPluginDataInfo: vi.fn(async () => null),
}));
vi.mock("../store/projectStore", () => ({
  useProjectStore: Object.assign(
    (selector: (s: unknown) => unknown) => selector({ project: null }),
    { getState: () => ({ load: vi.fn(async () => {}) }) },
  ),
}));

import { usePluginStore } from "../store/pluginStore";
import { PluginsView } from "./PluginsView";

beforeEach(() => {
  usePluginStore.setState({ selectedId: null });
});

describe("the Plugins view and the catalogs", () => {
  it("names the catalog an installed plugin came from on its page", async () => {
    usePluginStore.setState({ selectedId: "acme_widget" });
    render(<PluginsView />);
    expect(await screen.findByText(/v1\.0\.0 by Acme · Utility · Acme catalog/)).toBeTruthy();
  });

  it("opens Browse from the banner of a plugin that is not installed", async () => {
    usePluginStore.setState({ selectedId: "acme_absent" });
    render(<PluginsView />);
    await userEvent.click(await screen.findByRole("button", { name: "Browse Plugins" }));
    expect(await screen.findByText("Acme Absent")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Install" })).toBeTruthy();
  });
});
