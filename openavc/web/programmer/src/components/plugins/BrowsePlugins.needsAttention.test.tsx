import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";

// A plugin installed from Browse whose install left a dependency unmet says
// so on its card, with each line the server names and Retry.

const LINE = "acme-sdk>=1.0 could not be installed (its download from PyPI failed)";

const mocks = vi.hoisted(() => ({ installed: [] as unknown[] }));

vi.mock("../../store/pluginStore", () => {
  const state = {
    catalogPlugins: [{
      id: "acme_widget", name: "Acme Widget", catalog: "community", catalog_name: "Community",
      file: "acme_widget/acme_widget_plugin.py",
      file_url: "https://catalog.acme.test/acme_widget/acme_widget_plugin.py",
      format: "python", category: "utility", version: "1.0.0", author: "Acme", license: "MIT",
      platforms: ["all"], capabilities: [], verified: true, description: "An Acme plugin.",
    }],
    catalogs: [{ id: "community", name: "Community", description: "", error: null }],
    get installedPlugins() { return mocks.installed; },
    updates: [],
    catalogsLoading: false,
    catalogsError: null,
    installingIds: new Set<string>(),
    loadCatalogs: vi.fn(),
    installCatalogPlugin: vi.fn(),
    updateCatalogPlugin: vi.fn(),
    uninstallPlugin: vi.fn(),
    retryDependencies: vi.fn(),
  };
  return { usePluginStore: (selector: (s: unknown) => unknown) => selector(state) };
});

import { BrowsePlugins } from "./BrowsePlugins";
import { useConnectionStore } from "../../store/connectionStore";

beforeEach(() => {
  useConnectionStore.setState({ liveState: { "system.version": "0.37.0" } });
});

describe("Browse Plugins, a plugin whose install left a dependency unmet", () => {
  it("says Needs attention, with the line and Retry", () => {
    mocks.installed = [{
      id: "acme_widget", name: "Acme Widget", version: "1.0.0", source: "community",
      status: "loaded", needs_attention: [{ text: LINE, retry: true }],
      catalog: "community", catalog_name: "Community",
    }];
    render(<BrowsePlugins />);

    expect(screen.getByText("Needs attention")).toBeTruthy();
    expect(screen.getByText(LINE)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
    expect(screen.queryByText("Did not load")).toBeNull();
  });
});
