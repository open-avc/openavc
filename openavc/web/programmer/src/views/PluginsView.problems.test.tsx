import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// A running plugin whose short guest address could not be set up says so on
// its page, from the server's problem record, and its Guest URL is the long
// address guests can still use, never the short one another plugin holds.

const HELD =
  "The short guest address /acme is not set up: the plugin Acme First already had it " +
  "when this plugin started. Guests can use /api/plugins/acme_widget/guest instead.";

const base = {
  plugin_id: "acme_widget", name: "Acme Widget", version: "1.0.0", author: "Acme",
  status: "running", category: "utility", installed: true, compatible: true,
  platforms: ["all"], capabilities: ["guest_endpoints"], guest_alias: "acme",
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

async function openDetails() {
  const toggle = await screen.findByRole("button", { name: /Plugin Details/ });
  await userEvent.click(toggle);
  return toggle.closest("section") as HTMLElement;
}

describe("a plugin's problem record", () => {
  it("shows a short guest address that was not set up, outside the folded details", async () => {
    current = { ...base, problems: { guest_alias: HELD } };
    render(<PluginsView />);
    const note = await screen.findByText(HELD);
    expect(note.closest("section")).toBeNull();

    const section = await openDetails();
    expect(within(section).getByText("/api/plugins/acme_widget/guest")).toBeTruthy();
    expect(within(section).queryByText("/acme")).toBeNull();
  });

  it("shows nothing, and the short Guest URL, when the address was set up", async () => {
    current = base;
    render(<PluginsView />);
    const section = await openDetails();
    expect(within(section).getByText("/acme")).toBeTruthy();
    expect(screen.queryByText(/is not set up/)).toBeNull();
  });

  it("drops the Guest URL when the guest addresses could not be set up at all", async () => {
    const sentence =
      "This plugin's guest addresses could not be set up. The Programmer's Log has the details.";
    current = { ...base, problems: { guest_routes: sentence } };
    render(<PluginsView />);
    await screen.findByText(sentence);
    const section = await openDetails();
    expect(within(section).queryByText("Guest URL")).toBeNull();
  });
});
