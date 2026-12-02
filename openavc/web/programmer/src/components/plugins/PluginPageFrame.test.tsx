import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";

// A plugin's own page in the IDE: its file in a sandboxed frame, told the
// theme, the plugin's own state and a token for its own routes, and heard
// when it says it has unsaved changes or asks for another view.

const mocks = vi.hoisted(() => ({
  token: vi.fn(async (_id: string) => ({
    token: "token-1", expires_at: 0, auth_required: true, scope: "full",
  })),
  showError: vi.fn(),
}));

vi.mock("../../api/restClient", () => ({ getPluginExtToken: mocks.token }));
// As the Programmer is served, at /programmer/.
vi.mock("../../api/base", () => ({ BASE: "/api" }));
vi.mock("../../store/toastStore", () => ({ showError: mocks.showError }));

import type { PluginExtension } from "../../api/restClient";
import { useConnectionStore } from "../../store/connectionStore";
import { useNavigationStore } from "../../store/navigationStore";
import { PluginPageFrame } from "./PluginPageFrame";
import {
  ownState, pageAllow, pageSandbox, pageSource, refreshDelay, stateChanges,
} from "./pluginPageHelpers";

const VIEW: PluginExtension = {
  id: "designer", label: "Widget Designer", plugin_id: "acme_widget", plugin_name: "Acme Widget",
  renderer: "page", page: "ui/designer.html", sandbox_permissions: ["allow-same-origin"],
  allow_features: ["fullscreen"], ext_auth: true,
};

/** Draw the view and load its frame; what the page was sent, newest last. */
async function open(view: PluginExtension = VIEW) {
  const drawn = render(<PluginPageFrame ext={view} />);
  const frame = screen.getByTitle(view.label) as HTMLIFrameElement;
  const sent: Array<Record<string, unknown>> = [];
  vi.spyOn(frame.contentWindow!, "postMessage").mockImplementation((message: unknown) => {
    sent.push(message as Record<string, unknown>);
  });
  await act(async () => { fireEvent.load(frame); });
  const say = (data: unknown, source: unknown = frame.contentWindow) => act(async () => {
    window.dispatchEvent(new MessageEvent("message", { data, source: source as Window }));
  });
  return { frame, sent, say, ...drawn };
}

beforeEach(() => {
  mocks.token.mockClear();
  mocks.showError.mockClear();
  document.documentElement.dataset.theme = "dark";
  document.documentElement.style.setProperty("--accent", "#8AB493");
  useConnectionStore.setState({
    liveState: { "plugin.acme_widget.level": 3, "plugin.acme_gadget.level": 9, "var.room": "a" },
    stateVersion: 1,
  });
  useNavigationStore.setState({ activeView: "plugin-view:acme_widget.designer", unsaved: null, pendingLeave: null });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the frame", () => {
  it("shows the plugin's file, sandboxed, with what the view was granted", async () => {
    const { frame } = await open();
    expect(frame.getAttribute("src")).toBe("/api/plugins/acme_widget/files/ui/designer.html");
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts allow-same-origin");
    expect(frame.getAttribute("allow")).toBe("fullscreen");
  });

  it("is granted scripts alone when the view asks for nothing", async () => {
    const { frame } = await open({ ...VIEW, sandbox_permissions: undefined, allow_features: undefined });
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
    expect(frame.hasAttribute("allow")).toBe(false);
  });

  it.each(["../other/page.html", "/etc/page.html", "ui\\page.html", "page.htm", "https://example.com/x.html", ""])(
    "loads no file for %j",
    (page) => {
      render(<PluginPageFrame ext={{ ...VIEW, page }} />);
      expect(screen.queryByTitle(VIEW.label)).toBeNull();
      expect(screen.getByText("Acme Widget did not name a page for this view.")).toBeInTheDocument();
    },
  );
});

describe("what the page is told", () => {
  it("opens with the theme, the plugin's own state and a token for its routes", async () => {
    const { sent } = await open();
    expect(mocks.token).toHaveBeenCalledWith("acme_widget");
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({
      type: "openavc:init", plugin_id: "acme_widget", view_id: "designer", scheme: "dark",
      state: { "plugin.acme_widget.level": 3 }, ext_token: "token-1",
    });
    expect(sent[0].state).toEqual({ "plugin.acme_widget.level": 3 });
    expect((sent[0].theme as Record<string, string>)["--accent"]).toBe("#8AB493");
  });

  it("is handed no token when the view declares no ext_auth", async () => {
    const { sent } = await open({ ...VIEW, ext_auth: undefined });
    expect(mocks.token).not.toHaveBeenCalled();
    expect(sent[0].ext_token).toBeUndefined();
  });

  it("hears each change to the plugin's own state, and nothing else's", async () => {
    const { sent } = await open();
    act(() => useConnectionStore.getState().applyStateUpdate?.({}));
    act(() => useConnectionStore.setState((s) => ({
      liveState: { "plugin.acme_widget.level": 4, "plugin.acme_widget.name": "Hall", "var.room": "b" },
      stateVersion: s.stateVersion + 1,
    })));
    expect(sent.slice(1)).toEqual([
      { type: "openavc:state", key: "plugin.acme_widget.level", value: 4 },
      { type: "openavc:state", key: "plugin.acme_widget.name", value: "Hall" },
    ]);
    act(() => useConnectionStore.setState((s) => ({ liveState: {}, stateVersion: s.stateVersion + 1 })));
    expect(sent.slice(3)).toEqual([
      { type: "openavc:state", key: "plugin.acme_widget.level", value: null },
      { type: "openavc:state", key: "plugin.acme_widget.name", value: null },
    ]);
  });

  it("is told the theme again when the IDE's changes", async () => {
    const { sent } = await open();
    await act(async () => {
      document.documentElement.style.setProperty("--accent", "#4a7d5c");
      document.documentElement.dataset.theme = "light";
      await Promise.resolve();
    });
    expect(sent).toHaveLength(2);
    expect(sent[1]).toMatchObject({ type: "openavc:theme", scheme: "light" });
    expect((sent[1].theme as Record<string, string>)["--accent"]).toBe("#4a7d5c");
  });

  it("is handed the next token before the last one ends", async () => {
    vi.useFakeTimers();
    const now = Date.now();
    mocks.token.mockResolvedValueOnce({
      token: "token-1", expires_at: now / 1000 + 600, auth_required: true, scope: "full",
    });
    mocks.token.mockResolvedValueOnce({
      token: "token-2", expires_at: now / 1000 + 43200, auth_required: true, scope: "full",
    });
    const { sent } = await open();
    await act(async () => { await vi.advanceTimersByTimeAsync(4 * 60 * 1000); });
    expect(sent).toHaveLength(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(61 * 1000); });
    expect(sent[1]).toEqual({ type: "openavc:token", ext_token: "token-2" });
  });

  it("is sent the opening message again when it asks", async () => {
    const { sent, say } = await open();
    await say({ type: "openavc:request-init" });
    expect(sent.map((m) => m.type)).toEqual(["openavc:init", "openavc:init"]);
  });
});

describe("what the page says", () => {
  it("has unsaved changes: the IDE asks before leaving, and stops asking once saved", async () => {
    const { say } = await open();
    await say({ type: "openavc:unsaved", unsaved: true });
    expect(useNavigationStore.getState().unsaved).toBe("Widget Designer");

    act(() => useNavigationStore.getState().navigateTo("devices"));
    expect(useNavigationStore.getState().activeView).toBe("plugin-view:acme_widget.designer");
    expect(useNavigationStore.getState().pendingLeave).toEqual({ view: "devices", focus: undefined });

    await say({ type: "openavc:unsaved", unsaved: false });
    expect(useNavigationStore.getState().unsaved).toBeNull();
    expect(useNavigationStore.getState().pendingLeave).toBeNull();
    act(() => useNavigationStore.getState().navigateTo("devices"));
    expect(useNavigationStore.getState().activeView).toBe("devices");
  });

  it("takes back its unsaved changes when the view closes", async () => {
    const { say, unmount } = await open();
    await say({ type: "openavc:unsaved", unsaved: true });
    unmount();
    expect(useNavigationStore.getState().unsaved).toBeNull();
  });

  it("opens another of the IDE's views, and no name that is not one", async () => {
    const { say } = await open();
    await say({ type: "openavc:navigate", view: "not-a-view" });
    expect(useNavigationStore.getState().activeView).toBe("plugin-view:acme_widget.designer");
    await say({ type: "openavc:navigate", view: "devices" });
    expect(useNavigationStore.getState().activeView).toBe("devices");
  });

  it("shows a failure the page reports, under the view's name", async () => {
    const { say } = await open();
    await say({ type: "openavc:error", message: "The design could not be read." });
    expect(mocks.showError).toHaveBeenCalledWith("Widget Designer: The design could not be read.");
  });

  it("is heard only from the frame's own window", async () => {
    const { say } = await open();
    await say({ type: "openavc:unsaved", unsaved: true }, window);
    expect(useNavigationStore.getState().unsaved).toBeNull();
  });
});

describe("the helpers", () => {
  it("serve a page from the plugin's files, under the API's base path", () => {
    expect(pageSource(VIEW, "/tunnel/abc/api")).toBe(
      "/tunnel/abc/api/plugins/acme_widget/files/ui/designer.html",
    );
    expect(pageSource({ ...VIEW, page: undefined }, "/api")).toBeNull();
    expect(pageSandbox({ ...VIEW, sandbox_permissions: ["allow-forms", "allow-modals"] })).toBe(
      "allow-scripts allow-forms allow-modals",
    );
    expect(pageAllow({ ...VIEW, allow_features: [] })).toBeUndefined();
  });

  it("show a page the keys its state_pattern names", () => {
    const state = { "plugin.acme_widget.a.level": 1, "plugin.acme_widget.b.level": 2, "var.x": 3 };
    expect(ownState(state, { ...VIEW, state_pattern: "plugin.acme_widget.a.*" })).toEqual({
      "plugin.acme_widget.a.level": 1,
    });
    expect(stateChanges({ a: 1, b: 2 }, { a: 1, b: 3, c: 4 })).toEqual([["b", 3], ["c", 4]]);
  });

  it("fetch the next token five minutes before the last one ends", () => {
    expect(refreshDelay(1000, 0)).toBe(1000 * 1000 - 5 * 60 * 1000);
    expect(refreshDelay(10, 0)).toBe(1000);
    expect(refreshDelay(10 ** 10, 0)).toBe(2 ** 31 - 1);
  });
});
