import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

// Browse lists every plugin catalog's plugins, each catalog under its name.
// A card belongs to its catalog: Install asks for that catalog's address, and
// a card whose ID is installed from somewhere else offers neither Install nor
// Update, since the installed plugin is updated only from its own catalog.

const mocks = vi.hoisted(() => ({
  install: vi.fn(async (_id: string, _fileUrl: string) => undefined),
  update: vi.fn(async (_id: string, _fileUrl: string) => undefined),
  plugins: [] as unknown[],
  catalogs: [] as unknown[],
  installed: [] as unknown[],
  updates: [] as unknown[],
  error: null as string | null,
}));

vi.mock("../../store/pluginStore", () => {
  const state = {
    get catalogPlugins() { return mocks.plugins; },
    get catalogs() { return mocks.catalogs; },
    get installedPlugins() { return mocks.installed; },
    get updates() { return mocks.updates; },
    catalogsLoading: false,
    get catalogsError() { return mocks.error; },
    installingIds: new Set<string>(),
    loadCatalogs: vi.fn(),
    installCatalogPlugin: mocks.install,
    updateCatalogPlugin: mocks.update,
    uninstallPlugin: vi.fn(),
  };
  return { usePluginStore: (selector: (s: unknown) => unknown) => selector(state) };
});

import { BrowsePlugins } from "./BrowsePlugins";
import { useConnectionStore } from "../../store/connectionStore";

const COMMUNITY = { id: "community", name: "Community", description: "Plugins anyone can add to.", error: null };
const ACME = { id: "acme", name: "Acme", description: "Plugins published by Acme.", error: null };

function plugin(catalog: typeof COMMUNITY, id: string, name: string, version = "1.0.0") {
  return {
    id, name, catalog: catalog.id, catalog_name: catalog.name,
    file: `utility/${id}`, file_url: `https://catalog.acme.test/${catalog.id}/utility/${id}`,
    format: "directory", category: "utility", version, author: "Acme", license: "MIT",
    platforms: ["all"], capabilities: [], verified: false, description: `${name} from ${catalog.name}.`,
  };
}

function installed(id: string, catalog: string | undefined, version = "1.0.0") {
  return { id, name: id, version, source: "community", status: "loaded", catalog };
}

/** The card that shows `name`: the nearest box that also holds its action. */
function cardOf(name: string): HTMLElement {
  let node = screen.getByText(name) as HTMLElement;
  while (!within(node).queryByText(/Install|Installed|Update|different plugin/)) {
    node = node.parentElement as HTMLElement;
  }
  return node;
}

beforeEach(() => {
  useConnectionStore.setState({ liveState: { "system.version": "0.42.0" } });
  mocks.install.mockClear();
  mocks.update.mockClear();
  mocks.plugins = [];
  mocks.catalogs = [COMMUNITY, ACME];
  mocks.installed = [];
  mocks.updates = [];
  mocks.error = null;
});

describe("Browse Plugins with more than one catalog", () => {
  it("lists each catalog's plugins under its name", () => {
    mocks.plugins = [plugin(COMMUNITY, "acme_gadget", "Acme Gadget"), plugin(ACME, "acme_widget", "Acme Widget")];
    render(<BrowsePlugins />);
    const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual(["Community", "Acme"]);
    expect(screen.getByText("Plugins published by Acme.")).toBeTruthy();
    const acme = screen.getByRole("heading", { name: "Acme" }).parentElement!.parentElement!;
    expect(within(acme).getByText("Acme Widget")).toBeTruthy();
    expect(within(acme).queryByText("Acme Gadget")).toBeNull();
  });

  it("names no catalog while only one has plugins", () => {
    mocks.plugins = [plugin(COMMUNITY, "acme_gadget", "Acme Gadget")];
    render(<BrowsePlugins />);
    expect(screen.queryByRole("heading", { level: 3 })).toBeNull();
    expect(screen.getByText("Acme Gadget")).toBeTruthy();
  });

  it("installs a plugin from the address its own catalog gives", () => {
    mocks.plugins = [plugin(ACME, "acme_widget", "Acme Widget")];
    render(<BrowsePlugins />);
    fireEvent.click(screen.getByRole("button", { name: /Install/ }));
    expect(mocks.install).toHaveBeenCalledWith(
      "acme_widget", "https://catalog.acme.test/acme/utility/acme_widget",
    );
  });

  it("says which catalog could not be loaded and still lists the other", () => {
    mocks.catalogs = [COMMUNITY, { ...ACME, error: "This computer is offline." }];
    mocks.plugins = [plugin(COMMUNITY, "acme_gadget", "Acme Gadget")];
    render(<BrowsePlugins />);
    expect(screen.getByText("Could not load the Acme catalog.")).toBeTruthy();
    expect(screen.getByText("This computer is offline.")).toBeTruthy();
    expect(screen.getByText("Acme Gadget")).toBeTruthy();
    expect(screen.queryByText("Could not load the plugin catalogs.")).toBeNull();
  });

  it("says so once when no catalog could be loaded", () => {
    mocks.catalogs = [
      { ...COMMUNITY, error: "This computer is offline." },
      { ...ACME, error: "This computer is offline." },
    ];
    render(<BrowsePlugins />);
    expect(screen.getByText("Could not load the plugin catalogs.")).toBeTruthy();
    expect(screen.getAllByText("This computer is offline.")).toHaveLength(1);
    expect(screen.queryByText(/No plugins available/)).toBeNull();
  });

  it("says so when the catalogs could not be asked for at all", () => {
    mocks.catalogs = [];
    mocks.error = "The server did not answer.";
    render(<BrowsePlugins />);
    expect(screen.getByText("Could not load the plugin catalogs.")).toBeTruthy();
    expect(screen.getByText("The server did not answer.")).toBeTruthy();
  });
});

describe("Browse Plugins, the same ID in two catalogs", () => {
  beforeEach(() => {
    mocks.plugins = [
      plugin(COMMUNITY, "acme_widget", "Community Widget", "9.0.0"),
      plugin(ACME, "acme_widget", "Acme Widget", "1.1.0"),
    ];
  });

  it("offers both while neither is installed", () => {
    render(<BrowsePlugins />);
    expect(screen.getAllByRole("button", { name: /Install/ })).toHaveLength(2);
  });

  it("updates the installed one from its own catalog and offers nothing on the other", () => {
    mocks.installed = [installed("acme_widget", "acme")];
    // The server's update rule found the newer version in the plugin's own catalog.
    mocks.updates = [{
      plugin_id: "acme_widget", name: "Acme Widget", catalog: "acme", installed_version: "1.0.0",
      version: "1.1.0", file_url: "https://catalog.acme.test/acme/utility/acme_widget",
    }];
    render(<BrowsePlugins />);
    const other = cardOf("Community Widget");
    expect(within(other).getByText("A different plugin with this ID is installed")).toBeTruthy();
    expect(within(other).queryByRole("button")).toBeNull();
    fireEvent.click(within(cardOf("Acme Widget")).getByRole("button", { name: /Update/ }));
    expect(mocks.update).toHaveBeenCalledWith(
      "acme_widget", "https://catalog.acme.test/acme/utility/acme_widget",
    );
    expect(screen.getByText(/2 of 2 plugins · 1 installed/)).toBeTruthy();
  });

  it("offers nothing on either card for an installed plugin with no catalog of its own", () => {
    mocks.installed = [{ ...installed("acme_widget", undefined), part_of_system: true }];
    render(<BrowsePlugins />);
    expect(screen.getAllByText("A different plugin with this ID is installed")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /Install|Update/ })).toBeNull();
  });
});
