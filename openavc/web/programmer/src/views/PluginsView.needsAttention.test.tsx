import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";

// A plugin whose install left a dependency unmet is installed and can be
// enabled: the Installed list marks it, and its page says what needs
// attention, with Retry.

const LINE = "acme-sdk>=1.0 could not be installed (pip could not install it; the Log has pip's message)";

const plugin = {
  plugin_id: "acme_widget", name: "Acme Widget", version: "1.0.0", author: "",
  description: "", category: "", status: "stopped", installed: true, compatible: true,
  platforms: ["all"], capabilities: [], enabled: false,
  needs_attention: [{ text: LINE, retry: true }],
};

vi.mock("../api/restClient", () => ({
  listPlugins: vi.fn(async () => [plugin]),
  getPlugin: vi.fn(async () => plugin),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginConfig: vi.fn(async () => ({ plugin_id: "acme_widget", config: {} })),
  browsePluginCatalogs: vi.fn(async () => ({ plugins: [], catalogs: [], error: null })),
  listPluginUpdates: vi.fn(async () => ({ updates: [], error: null })),
  listInstalledPlugins: vi.fn(async () => ({ plugins: [] })),
  getPluginDataInfo: vi.fn(async () => null),
  listCapabilityWords: vi.fn(async () => ({ capabilities: [] })),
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
  usePluginStore.setState({ selectedId: "acme_widget", capabilityWords: [] });
});

describe("a plugin whose install left a dependency unmet", () => {
  it("is marked in the list, says what needs attention, and still offers Enable", async () => {
    render(<PluginsView />);

    expect(await screen.findByText(LINE)).toBeTruthy();
    expect(screen.getByText("Needs Attention")).toBeTruthy();
    expect(screen.getByText(/\(needs attention\)/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Enable$/ })).toBeTruthy();
  });
});
