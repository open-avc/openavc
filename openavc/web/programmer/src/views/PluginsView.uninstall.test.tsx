import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// A plugin's page holds its Uninstall back by the server's answer in the
// Installed list (`uninstall_refusal`), whatever the plugin's status: one the
// project has enabled is held back whether or not it is running.

const ENABLED = "Plugin 'acme_widget' is currently enabled in the project. Disable it before uninstalling.";

const base = {
  plugin_id: "acme_widget", name: "Acme Widget", version: "1.0.0", author: "",
  description: "", category: "", status: "stopped", installed: true, compatible: true,
  platforms: ["all"], capabilities: [], enabled: false,
};

let current: Record<string, unknown> = base;

const mocks = vi.hoisted(() => ({
  uninstall: vi.fn(async (_id: string, _options?: { removeData?: boolean }) => undefined),
}));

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
  getPluginDataInfo: vi.fn(async (id: string) => ({ plugin_id: id, exists: false, size_bytes: 0 })),
  listCapabilityWords: vi.fn(async () => ({ capabilities: [] })),
  uninstallPlugin: mocks.uninstall,
}));
vi.mock("../store/projectStore", () => ({
  useProjectStore: Object.assign(
    (selector: (s: unknown) => unknown) => selector({ project: null }),
    { getState: () => ({ load: vi.fn(async () => {}) }) },
  ),
}));

import { usePluginStore } from "../store/pluginStore";
import { PluginsView } from "./PluginsView";

const uninstallButton = () => screen.findByRole("button", { name: "Uninstall" });

beforeEach(() => {
  mocks.uninstall.mockClear();
  usePluginStore.setState({ plugins: [], selectedId: "acme_widget", capabilityWords: [] });
});

describe("a plugin's page, its Uninstall", () => {
  it("is held back by the server's sentence for a plugin that is enabled but not running", async () => {
    current = { ...base, status: "error", error: "It could not start.", enabled: true, uninstall_refusal: ENABLED };
    render(<PluginsView />);
    expect((await uninstallButton()).title).toBe(ENABLED);

    fireEvent.click(await uninstallButton());

    expect((await screen.findByRole("alert")).textContent).toContain(ENABLED);
    expect(screen.queryByText("Uninstall this plugin?")).toBeNull();
    expect(mocks.uninstall).not.toHaveBeenCalled();
  });

  it("opens the confirm for a running plugin the server would uninstall", async () => {
    current = { ...base, status: "running" };
    render(<PluginsView />);

    fireEvent.click(await uninstallButton());

    expect(screen.getByText("Uninstall this plugin?")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("uninstalls from the confirm and leaves the page", async () => {
    current = base;
    render(<PluginsView />);
    fireEvent.click(await uninstallButton());
    fireEvent.click(screen.getByText("Yes, Uninstall"));

    await waitFor(() => expect(mocks.uninstall).toHaveBeenCalledWith("acme_widget", { removeData: false }));
    await waitFor(() => expect(usePluginStore.getState().selectedId).toBeNull());
  });
});
