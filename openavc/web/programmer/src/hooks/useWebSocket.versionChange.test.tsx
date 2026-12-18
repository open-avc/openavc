import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, renderHook } from "@testing-library/react";

// A Programmer tab left open across an update keeps running the screens it
// loaded with. When its connection comes back to another version, it says
// so with a Reload button, and never reloads by itself.

type Close = { code: number; reason: string };

const lifecycle = vi.hoisted(() => ({
  connect: [] as Array<() => void>,
  disconnect: [] as Array<(close: Close) => void>,
}));

vi.mock("../api/wsClient", () => ({
  ANOTHER_PAGE_CLOSE: 4015,
  connect: vi.fn(),
  disconnect: vi.fn(),
  send: vi.fn(),
  onMessage: vi.fn(() => () => {}),
  onConnect: vi.fn((h: () => void) => {
    lifecycle.connect.push(h);
    return () => {};
  }),
  onDisconnect: vi.fn((h: (close: Close) => void) => {
    lifecycle.disconnect.push(h);
    return () => {};
  }),
}));

vi.mock("../api/serverReady", () => ({ waitForServerReady: vi.fn() }));
vi.mock("../api/startupStatus", () => ({
  askStartupStatus: vi.fn(async () => ({ answered: false, status: null })),
}));

import { useWebSocket } from "./useWebSocket";
import { waitForServerReady } from "../api/serverReady";
import { askStartupStatus } from "../api/startupStatus";
import { useToastStore } from "../store/toastStore";
import { useProjectStore } from "../store/projectStore";
import { usePluginStore } from "../store/pluginStore";
import { usePanelDevicesStore } from "../store/panelDevicesStore";
import type { StartupStatus } from "../api/startupStatus";

const ready = (version: string): StartupStatus => ({
  phase: "ready", version, error: null, held: false, retryIn: null, problems: [],
});

beforeEach(() => {
  lifecycle.connect.length = 0;
  lifecycle.disconnect.length = 0;
  useToastStore.setState({ toasts: [] });
  useProjectStore.setState({ load: vi.fn(async () => false) } as never);
  usePluginStore.setState({ load: vi.fn(async () => true) } as never);
  usePanelDevicesStore.setState({ load: vi.fn(async () => {}) } as never);
});

async function firstConnect(version: string) {
  vi.mocked(askStartupStatus).mockResolvedValueOnce({ answered: true, status: ready(version) });
  renderHook(() => useWebSocket());
  await act(async () => lifecycle.connect.forEach((h) => h()));
}

async function reconnectTo(status: StartupStatus) {
  vi.mocked(waitForServerReady).mockResolvedValueOnce(status);
  await act(async () => {
    lifecycle.disconnect.forEach((h) => h({ code: 1006, reason: "" }));
    lifecycle.connect.forEach((h) => h());
  });
}

const messages = () => useToastStore.getState().toasts.map((t) => t.message);

describe("useWebSocket when the server comes back on another version", () => {
  it("says so once, with a Reload button that stays until it is dismissed", async () => {
    await firstConnect("0.42.1");
    await reconnectTo(ready("0.43.0"));

    const toasts = useToastStore.getState().toasts;
    expect(messages()).toEqual(["OpenAVC is now version 0.43.0. Reload this page to use it."]);
    expect(toasts[0].duration).toBe(0);
    expect(toasts[0].action?.label).toBe("Reload");

    await reconnectTo(ready("0.43.0"));
    expect(messages()).toHaveLength(1);
  });

  it("says nothing when it comes back on the version the tab loaded", async () => {
    await firstConnect("0.42.1");
    await reconnectTo(ready("0.42.1"));
    expect(messages()).toEqual([]);
  });

  it("says nothing for a server too old to name its version", async () => {
    await firstConnect("0.42.1");
    await reconnectTo(ready(""));
    expect(messages()).toEqual([]);
  });

  it("names the newest version when a second update lands before a reload", async () => {
    await firstConnect("0.42.1");
    await reconnectTo(ready("0.43.0"));
    await reconnectTo(ready("0.43.1"));
    expect(messages()).toEqual(["OpenAVC is now version 0.43.1. Reload this page to use it."]);
  });

  it("takes the notice down when the server goes back to the tab's own version", async () => {
    await firstConnect("0.42.1");
    await reconnectTo(ready("0.43.0"));
    await reconnectTo(ready("0.42.1"));
    expect(messages()).toEqual([]);
  });
});
