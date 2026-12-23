import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook } from "@testing-library/react";

// A script that starts failing while the Scripts view is open marks its row:
// the view re-asks the server's record when the server says it changed, and
// needs no log line to hear of it, which a paused Log view keeps out.

const socket = vi.hoisted(() => ({
  handlers: [] as Array<(msg: Record<string, unknown>) => void>,
}));

vi.mock("../../api/wsClient", () => ({
  connect: vi.fn(),
  disconnect: vi.fn(),
  send: vi.fn(),
  onMessage: vi.fn((h: (msg: Record<string, unknown>) => void) => {
    socket.handlers.push(h);
    return () => {};
  }),
  onConnect: vi.fn(() => () => {}),
  onDisconnect: vi.fn(() => () => {}),
}));

vi.mock("../../api/serverReady", () => ({ waitForServerReady: vi.fn() }));
vi.mock("../../api/startupStatus", () => ({
  askStartupStatus: vi.fn(async () => ({ answered: false, status: null })),
}));

import { useWebSocket } from "../../hooks/useWebSocket";
import { useLogStore } from "../../store/logStore";
import { REASK_AFTER_MS, useScriptErrorsRefresh } from "./useScriptErrorsRefresh";

function receive(msg: Record<string, unknown>) {
  act(() => socket.handlers.forEach((h) => h(msg)));
}

function wait(ms: number) {
  act(() => { vi.advanceTimersByTime(ms); });
}

const changed = { type: "script.errors.changed" };

function openScriptsView(refresh: () => void) {
  return renderHook(() => {
    useWebSocket();
    useScriptErrorsRefresh(refresh);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  socket.handlers.length = 0;
  useLogStore.setState({ logEntries: [], logPaused: false });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("the Scripts view re-asks what is failing in the scripts", () => {
  it("when the server says what is failing changed, with the Log view paused", () => {
    // Pause keeps every incoming log line out of the log, and stays on after
    // the Log view is left, so no log line can be what the view waits for.
    useLogStore.setState({ logPaused: true });
    const refresh = vi.fn();
    openScriptsView(refresh);

    receive(changed);
    wait(REASK_AFTER_MS);

    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("once for a failing handler, whose own message comes with the change", () => {
    const refresh = vi.fn();
    openScriptsView(refresh);

    receive(changed);
    receive({ type: "script.error", script_id: "room_logic", handler: "on_press" });
    wait(REASK_AFTER_MS);

    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("at most once a window for a timer failing every tick, and after the last one", () => {
    const refresh = vi.fn();
    openScriptsView(refresh);

    const tick = REASK_AFTER_MS / 5;
    for (let i = 0; i < 20; i++) {
      receive(changed);
      wait(tick);
    }
    const duringTheRun = refresh.mock.calls.length;
    expect(duringTheRun).toBeGreaterThan(0);
    expect(duringTheRun).toBeLessThanOrEqual(Math.ceil((20 * tick) / REASK_AFTER_MS));

    // The last change is read: one more ask lands after it.
    receive(changed);
    wait(REASK_AFTER_MS);
    expect(refresh.mock.calls.length).toBe(duringTheRun + 1);
  });

  it("nothing on opening for changes heard before the view opened", () => {
    // The view asks for the record itself when it opens.
    const before = vi.fn();
    const first = openScriptsView(before);
    receive(changed);
    wait(REASK_AFTER_MS);
    first.unmount();
    socket.handlers.length = 0;

    const refresh = vi.fn();
    openScriptsView(refresh);
    wait(REASK_AFTER_MS);

    expect(refresh).not.toHaveBeenCalled();
  });

  it("nothing once the view has closed", () => {
    const refresh = vi.fn();
    const view = openScriptsView(refresh);

    receive(changed);
    view.unmount();
    wait(REASK_AFTER_MS);

    expect(refresh).not.toHaveBeenCalled();
  });
});
