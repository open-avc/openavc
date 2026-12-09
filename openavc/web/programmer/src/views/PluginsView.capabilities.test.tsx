import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// An installed plugin's details list what it declares in the same words its
// card in Browse used, from the server, and do not call them "granted": a
// capability is the plugin's own declaration, not a sandbox.

const installed = {
  plugin_id: "acme_widget", name: "Acme Widget", version: "1.0.0", author: "Acme",
  status: "stopped", category: "utility", installed: true, compatible: true,
  platforms: ["all"], capabilities: ["acme_usb", "acme_read"],
};

vi.mock("../api/restClient", () => ({
  listPlugins: vi.fn(async () => [installed]),
  getPlugin: vi.fn(async () => installed),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginConfig: vi.fn(async () => ({ plugin_id: "acme_widget", config: {} })),
  browsePluginCatalogs: vi.fn(async () => ({ plugins: [], catalogs: [], error: null })),
  listPluginUpdates: vi.fn(async () => ({ updates: [], error: null })),
  listInstalledPlugins: vi.fn(async () => ({ plugins: [] })),
  getPluginDataInfo: vi.fn(async () => null),
  listCapabilityWords: vi.fn(async () => ({
    capabilities: [
      { name: "acme_read", words: "Reads Acme things" },
      { name: "acme_usb", words: "Uses Acme ports" },
    ],
  })),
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

describe("an installed plugin's details", () => {
  it("lists its capabilities in the server's words, and never as granted", async () => {
    render(<PluginsView />);
    const toggle = await screen.findByRole("button", { name: /Plugin Details/ });
    expect(toggle.textContent).not.toMatch(/granted/i);
    await userEvent.click(toggle);
    const section = toggle.closest("section") as HTMLElement;
    await within(section).findByText("Uses Acme ports");
    const items = within(section).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(["Reads Acme things", "Uses Acme ports"]);
    expect(items.map((li) => li.getAttribute("title"))).toEqual(["acme_read", "acme_usb"]);
  });
});
