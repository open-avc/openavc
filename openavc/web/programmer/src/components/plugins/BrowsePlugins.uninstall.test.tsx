import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// A Browse card's Uninstall, through the real plugin store: it is held back
// by the server's answer in the installed list, it asks before it uninstalls,
// and a refusal of the uninstall itself is said on the card.

const ENABLED = "Plugin 'acme_widget' is currently enabled in the project. Disable it before uninstalling.";
const IN_USE =
  "Hall Display uses a driver that is part of this plugin. Open the device and choose another driver, or delete it, first.";

const CATALOG = { id: "community", name: "Community", description: "Plugins anyone can add to.", error: null };
const LISTED = {
  id: "acme_widget", name: "Acme Widget", catalog: "community", catalog_name: "Community",
  file: "utility/acme_widget", file_url: "https://catalog.acme.test/community/utility/acme_widget",
  format: "directory", category: "utility", version: "1.0.0", author: "Acme", license: "MIT",
  platforms: ["all"], capabilities: [], verified: false, description: "An invented plugin.",
};
const INSTALLED = {
  id: "acme_widget", name: "Acme Widget", version: "1.0.0", source: "community",
  status: "loaded", catalog: "community",
};

const mocks = vi.hoisted(() => ({
  installed: [] as Record<string, unknown>[],
  uninstall: vi.fn(async (_id: string, _options?: { removeData?: boolean }) => undefined),
}));

vi.mock("../../api/restClient", () => ({
  browsePluginCatalogs: vi.fn(async () => ({ plugins: [LISTED], catalogs: [CATALOG], error: null })),
  listInstalledPlugins: vi.fn(async () => ({ plugins: mocks.installed })),
  listPluginUpdates: vi.fn(async () => ({ updates: [], error: null })),
  listPlugins: vi.fn(async () => []),
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
  getPluginDataInfo: vi.fn(async (id: string) => ({ plugin_id: id, exists: false, size_bytes: 0 })),
  listCapabilityWords: vi.fn(async () => ({ capabilities: [] })),
  uninstallPlugin: mocks.uninstall,
}));
vi.mock("../../store/projectStore", () => ({
  useProjectStore: Object.assign(
    (selector: (s: unknown) => unknown) => selector({ project: null }),
    { getState: () => ({ load: vi.fn(async () => {}) }) },
  ),
}));

import { BrowsePlugins } from "./BrowsePlugins";
import { usePluginStore } from "../../store/pluginStore";

/** The card once the installed list has arrived. */
async function card(): Promise<HTMLElement> {
  render(<BrowsePlugins />);
  const mark = await screen.findByText("Installed");
  let node = mark as HTMLElement;
  while (!within(node).queryByText("Acme Widget")) node = node.parentElement as HTMLElement;
  return node;
}

const uninstallIn = (node: HTMLElement) => within(node).getByRole("button", { name: "Uninstall" });

beforeEach(() => {
  mocks.installed = [INSTALLED];
  mocks.uninstall.mockReset();
  mocks.uninstall.mockResolvedValue(undefined);
  usePluginStore.setState({ catalogPlugins: [], catalogs: [], installedPlugins: [], capabilityWords: [] });
});

describe("a Browse card's Uninstall", () => {
  it("is held back by the server's sentence, says it on the card and sends nothing", async () => {
    mocks.installed = [{ ...INSTALLED, uninstall_refusal: ENABLED }];
    const node = await card();
    expect(uninstallIn(node).title).toBe(ENABLED);

    fireEvent.click(uninstallIn(node));

    expect(await within(node).findByText(ENABLED)).toBeTruthy();
    expect(within(node).queryByText("Uninstall this plugin?")).toBeNull();
    expect(mocks.uninstall).not.toHaveBeenCalled();
  });

  it("asks before it uninstalls", async () => {
    const node = await card();

    fireEvent.click(uninstallIn(node));

    expect(within(node).getByText("Uninstall this plugin?")).toBeTruthy();
    expect(mocks.uninstall).not.toHaveBeenCalled();

    mocks.installed = [];
    fireEvent.click(within(node).getByText("Yes, Uninstall"));

    await waitFor(() => expect(mocks.uninstall).toHaveBeenCalledWith("acme_widget", { removeData: false }));
    expect(await within(node).findByRole("button", { name: /Install/ })).toBeTruthy();
  });

  it("says why on the card when the server refuses the uninstall itself", async () => {
    const node = await card();
    mocks.uninstall.mockRejectedValue(new Error(IN_USE));
    mocks.installed = [{ ...INSTALLED, uninstall_refusal: IN_USE }];

    fireEvent.click(uninstallIn(node));
    fireEvent.click(within(node).getByText("Yes, Uninstall"));

    expect(await within(node).findByText(IN_USE)).toBeTruthy();
    expect(within(node).getByText("Installed")).toBeTruthy();
    await waitFor(() => expect(uninstallIn(node).title).toBe(IN_USE));
  });

  it("takes back what it said once the plugin may be uninstalled", async () => {
    mocks.installed = [{ ...INSTALLED, uninstall_refusal: ENABLED }];
    const node = await card();
    mocks.installed = [INSTALLED];

    // The click says the sentence and asks again; the answer has gone.
    fireEvent.click(uninstallIn(node));

    await waitFor(() => expect(within(node).queryByText(ENABLED)).toBeNull());
    expect(uninstallIn(node).title).toBe("Uninstall");
  });

  it("is not offered for a plugin that is part of the system", async () => {
    mocks.installed = [{ ...INSTALLED, part_of_system: true, uninstall_refusal: "It is part of this system." }];
    const node = await card();
    expect(within(node).queryByRole("button", { name: "Uninstall" })).toBeNull();
  });
});
