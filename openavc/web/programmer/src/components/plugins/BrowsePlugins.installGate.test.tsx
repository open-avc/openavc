import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// Browse Plugins marks a plugin this OpenAVC is too old for, or one for
// another system, and does not offer Install, as Browse Drivers does for a
// driver. Before, Install was offered and the server refused the plugin after
// the download. Which systems a plugin runs on is the server's sentence
// (`not_for_this_system`), as is an installed plugin's update.

const mocks = vi.hoisted(() => ({
  install: vi.fn(async () => undefined),
  update: vi.fn(async () => undefined),
  plugins: [] as unknown[],
  installed: [] as unknown[],
  updates: [] as unknown[],
}));

vi.mock("../../store/pluginStore", () => {
  const state = {
    get catalogPlugins() { return mocks.plugins; },
    catalogs: [{ id: "community", name: "Community", description: "", error: null }],
    get installedPlugins() { return mocks.installed; },
    get updates() { return mocks.updates; },
    catalogsLoading: false,
    catalogsError: null,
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

function plugin(id: string, minOpenavc: string) {
  return {
    id, name: `Acme ${id}`, catalog: "community", catalog_name: "Community",
    file: `${id}/plugin.py`, file_url: `https://catalog.acme.test/${id}/plugin.py`,
    format: "python", category: "utility",
    version: "1.0.0", author: "Acme", license: "MIT", platforms: ["all"], capabilities: [],
    verified: true, description: "An Acme plugin.", min_openavc_version: minOpenavc,
  };
}

const ELSEWHERE = "Runs on Windows and Linux; this system is macOS";

beforeEach(() => {
  useConnectionStore.setState({ liveState: { "system.version": "0.37.0" } });
  mocks.install.mockClear();
  mocks.update.mockClear();
  mocks.installed = [];
  mocks.updates = [];
});

describe("Browse Plugins, a plugin that needs a newer OpenAVC", () => {
  it("is marked and its Install does nothing", () => {
    mocks.plugins = [plugin("future", "99.0.0")];
    render(<BrowsePlugins />);
    expect(screen.getByText("Needs OpenAVC v99.0.0")).toBeTruthy();
    const install = screen.getByRole("button", { name: /Install/ });
    expect(install).toBeDisabled();
    fireEvent.click(install);
    expect(mocks.install).not.toHaveBeenCalled();
  });

  it("is offered when this OpenAVC is new enough", () => {
    mocks.plugins = [plugin("today", "0.36.0")];
    render(<BrowsePlugins />);
    expect(screen.queryByText(/Needs OpenAVC/)).toBeNull();
    expect(screen.getByRole("button", { name: /Install/ })).not.toBeDisabled();
  });
});

describe("Browse Plugins, a plugin for another system", () => {
  it("says which systems it runs on and its Install does nothing", () => {
    mocks.plugins = [{ ...plugin("panel", "0.36.0"), not_for_this_system: ELSEWHERE }];
    render(<BrowsePlugins />);
    expect(screen.getByTestId("not-for-this-system").textContent).toBe(ELSEWHERE);
    const install = screen.getByRole("button", { name: /Install/ });
    expect(install).toBeDisabled();
    fireEvent.click(install);
    expect(mocks.install).not.toHaveBeenCalled();
  });

  it("says that before a newer OpenAVC it also needs", () => {
    mocks.plugins = [{ ...plugin("panel", "99.0.0"), not_for_this_system: ELSEWHERE }];
    render(<BrowsePlugins />);
    expect(screen.getByText(ELSEWHERE)).toBeTruthy();
    expect(screen.queryByText(/Needs OpenAVC/)).toBeNull();
  });
});

describe("Browse Plugins, an installed plugin's update", () => {
  const installed = { id: "panel", name: "Acme panel", version: "1.0.0", source: "community", catalog: "community" };
  const update = {
    plugin_id: "panel", name: "Acme panel", catalog: "community", installed_version: "1.0.0",
    version: "2.0.0", file_url: "https://catalog.acme.test/panel/plugin.py",
  };

  beforeEach(() => {
    mocks.plugins = [{ ...plugin("panel", "0.36.0"), version: "2.0.0" }];
    mocks.installed = [installed];
  });

  it("is offered as the server answers it", () => {
    mocks.updates = [update];
    render(<BrowsePlugins />);
    fireEvent.click(screen.getByRole("button", { name: /Update/ }));
    expect(mocks.update).toHaveBeenCalledWith("panel", "https://catalog.acme.test/panel/plugin.py");
  });

  it("is not offered when the server has none, whatever the catalog's version", () => {
    render(<BrowsePlugins />);
    expect(screen.queryByRole("button", { name: /Update/ })).toBeNull();
  });

  it("says when its new version does not run on this system", () => {
    mocks.updates = [{ ...update, not_for_this_system: ELSEWHERE }];
    render(<BrowsePlugins />);
    expect(screen.queryByRole("button", { name: /Update/ })).toBeNull();
    expect(screen.getByTitle(ELSEWHERE).textContent).toBe("v2.0.0 does not run on this system");
  });
});
