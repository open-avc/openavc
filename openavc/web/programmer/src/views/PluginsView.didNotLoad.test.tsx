import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// A plugin whose code did not load is installed: the Installed list names it
// with "did not load", and its page says why and offers what still works on
// it (Disable when the project turns it on, Uninstall), never Enable and
// never the "not installed" banner.

const REASON = "acme_widget_plugin.py: ImportError: Acme Widget needs the acme_sdk package.";

const base = {
  plugin_id: "acme_widget", name: "Acme Widget", version: "1.0.0", author: "",
  description: "", category: "", status: "load_failed", installed: true, compatible: true,
  platforms: [], capabilities: [], error: REASON, enabled: false,
};

let current: Record<string, unknown> = base;

vi.mock("../api/restClient", () => ({
  listPlugins: vi.fn(async () => [current]),
  getPlugin: vi.fn(async () => current),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginConfig: vi.fn(async () => ({ plugin_id: "acme_widget", config: {} })),
  browsePluginCatalogs: vi.fn(async () => ({ plugins: [], catalogs: [], error: null })),
  listPluginUpdates: vi.fn(async () => ({ updates: [], error: null })),
  listInstalledPlugins: vi.fn(async () => ({ plugins: [] })),
  getPluginDataInfo: vi.fn(async () => null),
  listCapabilityWords: vi.fn(async () => ({ capabilities: [] })),
  disablePlugin: vi.fn(async () => {
    current = { ...current, enabled: false };
  }),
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

describe("a plugin whose code did not load", () => {
  it("is listed as installed with why on its page, and offers Uninstall, not Enable", async () => {
    current = base;
    render(<PluginsView />);

    expect(await screen.findByText(REASON)).toBeTruthy();
    expect(screen.getByText(/\(did not load\)/)).toBeTruthy();
    expect(screen.getByText("Did Not Load")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Uninstall/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Enable$/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Disable/ })).toBeNull();
    expect(screen.queryByText(/which is not installed/)).toBeNull();
    expect(screen.queryByRole("button", { name: /Activate/ })).toBeNull();
  });

  it("offers Disable first when the project turns it on", async () => {
    current = { ...base, enabled: true };
    render(<PluginsView />);

    await screen.findByText(REASON);
    expect(await screen.findByRole("button", { name: /Disable/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Enable$/ })).toBeNull();
  });

  it("stops offering Disable once it is disabled", async () => {
    current = { ...base, enabled: true };
    render(<PluginsView />);

    fireEvent.click(await screen.findByRole("button", { name: /Disable/ }));

    await waitFor(() => expect(screen.queryByRole("button", { name: /Disable/ })).toBeNull());
    expect(screen.getByRole("button", { name: /Uninstall/ })).toBeTruthy();
  });
});
