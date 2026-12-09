import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";

// A card in Browse says, before Install, that a plugin runs as code on this
// server, and lists in words what this plugin declares it does. The words are
// the server's (its capability table); the card keeps none of its own.

const mocks = vi.hoisted(() => ({
  plugins: [] as unknown[],
  loadWords: vi.fn(async () => undefined),
}));

vi.mock("../../store/pluginStore", () => {
  const state = {
    get catalogPlugins() { return mocks.plugins; },
    catalogs: [{ id: "community", name: "Community", description: "", error: null }],
    installedPlugins: [],
    updates: [],
    catalogsLoading: false,
    catalogsError: null,
    installingIds: new Set<string>(),
    loadCatalogs: vi.fn(),
    installCatalogPlugin: vi.fn(),
    updateCatalogPlugin: vi.fn(),
    uninstallPlugin: vi.fn(),
    capabilityWords: [
      { name: "acme_read", words: "Reads Acme things" },
      { name: "acme_write", words: "Writes Acme things" },
      { name: "acme_usb", words: "Uses Acme ports" },
    ],
    loadCapabilityWords: mocks.loadWords,
  };
  return { usePluginStore: (selector: (s: unknown) => unknown) => selector(state) };
});

import { BrowsePlugins } from "./BrowsePlugins";
import { useConnectionStore } from "../../store/connectionStore";

function plugin(id: string, capabilities: string[]) {
  return {
    id, name: `Acme ${id}`, catalog: "community", catalog_name: "Community",
    file: `utility/${id}`, file_url: `https://catalog.acme.test/utility/${id}`,
    format: "directory", category: "utility",
    version: "1.0.0", author: "Acme", license: "MIT", platforms: ["all"], capabilities,
    verified: false, description: "An Acme plugin.",
  };
}

/** The card that shows `name`: the nearest box that also holds Install. */
function cardOf(name: string): HTMLElement {
  let node = screen.getByText(name) as HTMLElement;
  while (!within(node).queryByRole("button", { name: /Install/ })) {
    node = node.parentElement as HTMLElement;
  }
  return node;
}

beforeEach(() => {
  useConnectionStore.setState({ liveState: { "system.version": "0.42.0" } });
  mocks.loadWords.mockClear();
});

describe("Browse Plugins, what a plugin declares", () => {
  it("lists the words for each capability before Install, in the server's order", () => {
    mocks.plugins = [plugin("widget", ["acme_usb", "acme_read"])];
    render(<BrowsePlugins />);
    const card = cardOf("Acme widget");
    expect(within(card).getByText(/A plugin runs as code on this server\./)).toBeTruthy();
    const items = within(card).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(["Reads Acme things", "Uses Acme ports"]);
    expect(items.map((li) => li.getAttribute("title"))).toEqual(["acme_read", "acme_usb"]);
    const text = card.textContent ?? "";
    expect(text.indexOf("Uses Acme ports")).toBeLessThan(text.indexOf("Install"));
    expect(mocks.loadWords).toHaveBeenCalled();
  });

  it("shows a capability the server has no words for by its name", () => {
    mocks.plugins = [plugin("future", ["acme_read", "acme_teleport"])];
    render(<BrowsePlugins />);
    const items = within(cardOf("Acme future")).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(["Reads Acme things", "acme_teleport"]);
  });

  it("still says a plugin runs as code when it declares nothing", () => {
    mocks.plugins = [plugin("quiet", [])];
    render(<BrowsePlugins />);
    const card = cardOf("Acme quiet");
    expect(within(card).getByText("A plugin runs as code on this server.")).toBeTruthy();
    expect(within(card).queryByRole("list")).toBeNull();
    expect(within(card).queryByText(/declares/)).toBeNull();
  });
});
