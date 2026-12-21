import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// A plugin's surface view saves the same way the plugin's own page does: 1.5 s
// after the last change, at once when the view goes, and a matrix's preset
// buttons save the edit waiting before them and read the presets again after.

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

vi.mock("../../api/restClient", () => ({
  listPlugins: vi.fn(async () => [bridge]),
  getPlugin: vi.fn(async () => bridge),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginConfig: vi.fn(),
  updatePluginConfig: vi.fn(async () => ({ status: "updated", applied: "hot_applied" })),
  emitContextAction: vi.fn(),
}));
vi.mock("../../store/projectStore", () => ({
  useProjectStore: Object.assign(
    (selector: (s: unknown) => unknown) => selector({ project: null }),
    { getState: () => ({ load: vi.fn(async () => {}) }) },
  ),
}));

import * as api from "../../api/restClient";
import { useConnectionStore } from "../../store/connectionStore";
import { PluginViewRenderer } from "./PluginExtensions";

const ext = {
  id: "matrix", label: "Matrix", plugin_id: "acme_bridge", plugin_name: "Acme Bridge", renderer: "surface",
};

let presets: Record<string, unknown[]> = {};

beforeEach(() => {
  presets = {};
  vi.mocked(api.updatePluginConfig).mockClear();
  vi.mocked(api.emitContextAction).mockReset();
  vi.mocked(api.emitContextAction).mockImplementation(async (_id, action, params) => {
    if (action === "save_preset") presets = { ...presets, [String(params?.name)]: [] };
    return { status: "emitted" };
  });
  vi.mocked(api.getPluginConfig).mockReset();
  vi.mocked(api.getPluginConfig).mockImplementation(async () => ({
    plugin_id: "acme_bridge",
    config: { host: "broker.local", _presets: presets },
    needs_login: [],
  }));
  useConnectionStore.setState({
    liveState: {
      "plugin.acme_bridge.rx.mic1": "Mic 1",
      "plugin.acme_bridge.tx.amp1": "Amp 1",
    },
  });
});

const order = (fn: unknown) => vi.mocked(fn as () => unknown).mock.invocationCallOrder;

async function editHost(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByText("Plugin Settings"));
  await user.type(await screen.findByDisplayValue("broker.local"), "x");
}

describe("a plugin's surface view", () => {
  it("saves an edit at once when the view goes before the autosave", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<PluginViewRenderer ext={ext} />);
    await editHost(user);

    unmount();

    expect(api.updatePluginConfig).toHaveBeenCalledTimes(1);
    expect(api.updatePluginConfig).toHaveBeenCalledWith(
      "acme_bridge",
      expect.objectContaining({ host: "broker.localx" }),
    );
  });

  it("saves the edit waiting before a preset is saved, then reads the presets again", async () => {
    const user = userEvent.setup();
    render(<PluginViewRenderer ext={ext} />);
    await editHost(user);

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
  });
});
