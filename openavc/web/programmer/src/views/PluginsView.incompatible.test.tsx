import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// A plugin that is installed but is for another platform cannot run here.
// Its page says so and offers what still works on it: Uninstall, and Disable
// first while the project turns it on, which its Uninstall waits on. Never
// Enable. An update is offered when the server's update rule finds a new
// version that runs here, and named, without its Update, when that version
// does not run here either.

const ENABLED = "Plugin 'acme_widget' is currently enabled in the project. Disable it before uninstalling.";

const base = {
  plugin_id: "acme_widget", name: "Acme Widget", version: "1.0.0", author: "",
  description: "", category: "", status: "stopped", installed: true, compatible: false,
  platforms: ["linux_x64"], capabilities: [], enabled: false,
};

let current: Record<string, unknown> = base;

const mocks = vi.hoisted(() => ({
  uninstall: vi.fn(async (_id: string, _options?: { removeData?: boolean }) => undefined),
  updates: [] as unknown[],
}));

vi.mock("../api/restClient", () => ({
  listPlugins: vi.fn(async () => [current]),
  getPlugin: vi.fn(async () => current),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginConfig: vi.fn(async () => ({ plugin_id: "acme_widget", config: {} })),
  browsePluginCatalogs: vi.fn(async () => ({ plugins: [], catalogs: [], error: null })),
  listPluginUpdates: vi.fn(async () => ({ updates: mocks.updates, error: null })),
  listInstalledPlugins: vi.fn(async () => ({ plugins: [] })),
  getPluginDataInfo: vi.fn(async (id: string) => ({ plugin_id: id, exists: false, size_bytes: 0 })),
  listCapabilityWords: vi.fn(async () => ({ capabilities: [] })),
  uninstallPlugin: mocks.uninstall,
  disablePlugin: vi.fn(async () => {
    current = base;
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
  mocks.uninstall.mockClear();
  mocks.updates = [];
  usePluginStore.setState({ plugins: [], selectedId: "acme_widget", capabilityWords: [] });
});

describe("a plugin that is for another platform", () => {
  it("says so on its page and offers Uninstall, never Enable", async () => {
    current = base;
    render(<PluginsView />);

    expect(await screen.findByText("Platform Incompatible")).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Uninstall" }));
    fireEvent.click(screen.getByText("Yes, Uninstall"));

    await waitFor(() => expect(mocks.uninstall).toHaveBeenCalledWith("acme_widget", { removeData: false }));
    expect(screen.queryByRole("button", { name: /^Enable$/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Disable/ })).toBeNull();
  });

  it.each(["incompatible", "stopped"])(
    "offers Disable first while the project turns it on (status %s)",
    async (status) => {
      current = { ...base, status, enabled: true, uninstall_refusal: ENABLED };
      render(<PluginsView />);

      expect((await screen.findByRole("button", { name: "Uninstall" })).title).toBe(ENABLED);
      expect(screen.queryByRole("button", { name: /^Enable$/ })).toBeNull();
      fireEvent.click(await screen.findByRole("button", { name: /Disable/ }));

      await waitFor(() => expect(screen.queryByRole("button", { name: /Disable/ })).toBeNull());
      expect(screen.getByRole("button", { name: "Uninstall" }).title).not.toBe(ENABLED);
    },
  );
});

describe("an update of a plugin for another platform", () => {
  const update = {
    plugin_id: "acme_widget", name: "Acme Widget", catalog: "community", installed_version: "1.0.0",
    version: "2.0.0", file_url: "https://catalog.acme.test/community/utility/acme_widget",
  };

  it("is offered when its new version runs here", async () => {
    current = base;
    mocks.updates = [update];
    render(<PluginsView />);

    expect((await screen.findByTestId("update-available")).textContent).toContain(
      "Update available: v2.0.0 (installed v1.0.0)",
    );
    expect(screen.getByRole("button", { name: "Update" })).toBeTruthy();
    expect(screen.getByText("1 update available")).toBeTruthy();
  });

  it("says its new version does not run here either, with no Update", async () => {
    current = base;
    const elsewhere = "Runs on Linux (x64); this system is macOS";
    mocks.updates = [{ ...update, not_for_this_system: elsewhere }];
    render(<PluginsView />);

    expect((await screen.findByTestId("update-not-for-this-system")).textContent).toBe(elsewhere);
    expect(screen.queryByRole("button", { name: "Update" })).toBeNull();
    expect(screen.queryByText(/update available/)).toBeNull();
  });
});
