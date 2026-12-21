import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// The plugin page saves its settings and its surface layout by itself 1.5 s
// after the last change. Moving to another plugin before then saves the edit
// at once; it is never dropped. A matrix's preset buttons make the plugin
// write its own config: the edit waiting before one is saved first, so the
// autosave cannot later put back the presets as they were, and the page reads
// the presets again after.

const surfaceLayout = {
  type: "matrix",
  rows_state_pattern: "plugin.acme_bridge.rx.*",
  columns_state_pattern: "plugin.acme_bridge.tx.*",
  presets: true,
};

const bridge = {
  plugin_id: "acme_bridge",
  name: "Acme Bridge",
  version: "1.0.0",
  status: "running",
  category: "integration",
  config_schema: { host: { type: "string", label: "Host" } },
  surface_layout: surfaceLayout,
};

const gadget = {
  plugin_id: "acme_gadget",
  name: "Acme Gadget",
  version: "1.0.0",
  status: "running",
  category: "integration",
  config_schema: {},
};

vi.mock("../api/restClient", () => ({
  listPlugins: vi.fn(async () => [bridge, gadget]),
  getPlugin: vi.fn(async (id: string) => (id === "acme_bridge" ? bridge : gadget)),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginConfig: vi.fn(),
  updatePluginConfig: vi.fn(async () => ({ status: "updated", applied: "hot_applied" })),
  emitContextAction: vi.fn(async () => ({ status: "emitted" })),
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
import { useConnectionStore } from "../store/connectionStore";
import { usePluginStore } from "../store/pluginStore";
import { PluginsView } from "./PluginsView";

let presets: Record<string, unknown[]> = {};

beforeEach(() => {
  presets = {};
  vi.mocked(api.updatePluginConfig).mockClear();
  vi.mocked(api.emitContextAction).mockClear();
  vi.mocked(api.emitContextAction).mockImplementation(async (_id, action, params) => {
    if (action === "save_preset") presets = { ...presets, [String(params?.name)]: [] };
    return { status: "emitted" };
  });
  vi.mocked(api.getPluginConfig).mockReset();
  vi.mocked(api.getPluginConfig).mockImplementation(async (id: string) => ({
    plugin_id: id,
    config: id === "acme_bridge" ? { host: "broker.local", _presets: presets } : {},
    needs_login: [],
  }));
  useConnectionStore.setState({
    liveState: {
      "plugin.acme_bridge.rx.mic1": "Mic 1",
      "plugin.acme_bridge.tx.amp1": "Amp 1",
    },
  });
  usePluginStore.setState({ selectedId: "acme_bridge" });
});

const order = (fn: unknown) => vi.mocked(fn as () => unknown).mock.invocationCallOrder;

describe("the plugin page's autosave", () => {
  it("saves an edit at once when the page moves to another plugin before the autosave", async () => {
    render(<PluginsView />);
    await userEvent.type(await screen.findByDisplayValue("broker.local"), "x");

    act(() => usePluginStore.setState({ selectedId: "acme_gadget" }));

    expect(api.updatePluginConfig).toHaveBeenCalledTimes(1);
    expect(api.updatePluginConfig).toHaveBeenCalledWith(
      "acme_bridge",
      expect.objectContaining({ host: "broker.localx" }),
    );
  });

  it("saves the edit waiting before a preset is saved, then reads the presets again", async () => {
    const user = userEvent.setup();
    render(<PluginsView />);
    await user.type(await screen.findByDisplayValue("broker.local"), "x");

    await user.click(await screen.findByRole("button", { name: "Save as New..." }));
    await user.type(screen.getByPlaceholderText("Preset name"), "Show");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.emitContextAction).toHaveBeenCalledWith(
      "acme_bridge", "save_preset", { name: "Show" },
    ));
    expect(api.updatePluginConfig).toHaveBeenCalledTimes(1);
    expect(order(api.updatePluginConfig)[0]).toBeLessThan(order(api.emitContextAction)[0]);

    await user.click(screen.getByRole("button", { name: /No preset/ }));
    expect(await screen.findByRole("button", { name: "Show" })).toBeTruthy();

    // Nothing is left waiting to put the presets back as they were.
    await new Promise((r) => setTimeout(r, 1700));
    expect(api.updatePluginConfig).toHaveBeenCalledTimes(1);
  }, 10000);
});
