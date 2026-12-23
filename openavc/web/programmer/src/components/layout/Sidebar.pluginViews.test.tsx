import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// A plugin's page reaches this bar only through the `views` extension, which a
// plugin registers while it is running. So a plugin that fails to start takes
// its entry out of the bar and leaves nothing in its place: the page somebody
// used yesterday is gone, and the Plugins view that explains why is not where
// they would think to look.
//
// A plugin that is merely "stopped" is somebody having turned it off, and its
// page going with it is the point.

const mocks = vi.hoisted(() => ({
  plugins: [] as Array<Record<string, unknown>>,
  views: [] as Array<Record<string, unknown>>,
  liveState: {} as Record<string, unknown>,
}));

vi.mock("../../store/pluginStore", () => ({
  usePluginStore: (selector: (s: unknown) => unknown) =>
    selector({ plugins: mocks.plugins, extensions: { views: mocks.views } }),
}));

vi.mock("../../store/connectionStore", () => ({
  useConnectionStore: (selector: (s: unknown) => unknown) =>
    selector({ connected: true, liveState: mocks.liveState }),
}));

vi.mock("../../store/projectStore", () => ({
  useProjectStore: (selector: (s: unknown) => unknown) => selector({ dirty: false }),
}));

vi.mock("../../store/toastStore", () => ({ showError: vi.fn() }));

vi.mock("../../api/restClient", () => ({ getTunnelPrefix: () => "" }));

vi.mock("../../api/auth", () => ({
  getSessionToken: () => "t",
  hasSession: () => true,
  logout: vi.fn(),
}));

vi.mock("../shared/Modal", () => ({ Modal: () => null }));

import { Sidebar } from "./Sidebar";

function renderSidebar(onViewChange = vi.fn()) {
  render(<Sidebar activeView="dashboard" onViewChange={onViewChange} />);
  return onViewChange;
}

beforeEach(() => {
  mocks.plugins = [];
  mocks.views = [];
  mocks.liveState = {};
});

describe("Sidebar — a plugin whose page is missing", () => {
  it("says so when the plugin failed to start", async () => {
    mocks.plugins = [
      { plugin_id: "video_panel", name: "Video Streams", status: "error" },
    ];

    const onViewChange = renderSidebar();

    const entry = screen.getByRole("button", { name: "Video Streams is not running" });
    // And it leads somewhere that can explain it.
    await userEvent.click(entry);
    expect(onViewChange).toHaveBeenCalledWith("plugins");
  });

  it("says nothing about a plugin somebody turned off", () => {
    mocks.plugins = [
      { plugin_id: "video_panel", name: "Video Streams", status: "stopped" },
    ];

    renderSidebar();

    expect(screen.queryByRole("button", { name: /is not running/ })).toBeNull();
  });

  it("says nothing while the plugin is running and its page is present", () => {
    mocks.plugins = [
      { plugin_id: "video_panel", name: "Video Streams", status: "running" },
    ];
    mocks.views = [
      { plugin_id: "video_panel", id: "streams", label: "Video Streams" },
    ];

    renderSidebar();

    expect(screen.getByRole("button", { name: "Video Streams" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /is not running/ })).toBeNull();
  });
});

// Two plugins that each add a page are told apart by their icons: the entry
// draws the one its view names, and the plug when it names none, or one that
// is not in the icon set.
describe("Sidebar — a plugin page's icon", () => {
  function iconOf(label: string): string {
    const icon = screen.getByRole("button", { name: label }).querySelector("svg")!;
    return [...icon.classList].filter((c) => c.startsWith("lucide-")).join(" ");
  }

  it("is the one its view names", () => {
    mocks.views = [
      { plugin_id: "acme_a", id: "main", label: "Acme Mixer", icon: "sliders-horizontal" },
      { plugin_id: "acme_b", id: "main", label: "Acme Radio", icon: "radio" },
    ];
    renderSidebar();
    expect(iconOf("Acme Mixer")).toContain("lucide-sliders-horizontal");
    expect(iconOf("Acme Radio")).toContain("lucide-radio");
  });

  it("is the plug for a view that names none, or one the set does not have", () => {
    mocks.views = [
      { plugin_id: "acme_a", id: "main", label: "Acme Plain" },
      { plugin_id: "acme_b", id: "main", label: "Acme Typo", icon: "no-such-icon" },
    ];
    renderSidebar();
    expect(iconOf("Acme Plain")).toContain("lucide-plug");
    expect(iconOf("Acme Typo")).toContain("lucide-plug");
  });
});
