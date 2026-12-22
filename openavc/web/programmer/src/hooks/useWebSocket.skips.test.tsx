import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, renderHook } from "@testing-library/react";

// Why a trigger's fire or a macro's run did not go ahead, from the server's
// `trigger.skipped` and `macro.skipped`. Nothing in the Programmer read either,
// so a trigger that never ran looked the same as one nobody had set off.

const socket = vi.hoisted(() => ({
  handlers: [] as Array<(msg: Record<string, unknown>) => void>,
  disconnects: [] as Array<(close: { code: number; reason: string }) => void>,
}));

vi.mock("../api/wsClient", () => ({
  ANOTHER_PAGE_CLOSE: 4015,
  connect: vi.fn(),
  disconnect: vi.fn(),
  send: vi.fn(),
  onMessage: vi.fn((h: (msg: Record<string, unknown>) => void) => {
    socket.handlers.push(h);
    return () => {};
  }),
  onConnect: vi.fn(() => () => {}),
  onDisconnect: vi.fn((h: (close: { code: number; reason: string }) => void) => {
    socket.disconnects.push(h);
    return () => {};
  }),
}));

vi.mock("../api/serverReady", () => ({ waitForServerReady: vi.fn() }));
vi.mock("../api/startupStatus", () => ({
  askStartupStatus: vi.fn(async () => ({ answered: false, status: null })),
}));

import { useWebSocket } from "./useWebSocket";
import { useLogStore } from "../store/logStore";

function receive(msg: Record<string, unknown>) {
  act(() => socket.handlers.forEach((h) => h(msg)));
}

// The frames as the server pushes them: the bus payload under its type. On a
// trigger's `reason` is the code; on a macro's it is the sentence, so neither
// is what a reader keys on.
const TRIGGER_SKIPPED = {
  type: "trigger.skipped",
  trigger_id: "trg_dusk",
  reason: "cooldown",
  code: "cooldown",
  message: "The trigger's Cooldown had not passed since it last started its macro.",
};
const MACRO_SKIPPED = {
  type: "macro.skipped",
  macro_id: "lights_on",
  name: "Lights On",
  reason: "The macro was already running, and the macro's Overlap is set to Skip.",
  code: "macro_overlap",
  message: "The macro was already running, and the macro's Overlap is set to Skip.",
};

// The frame a client is sent as it connects, for a macro already running.
const RUNNING = {
  type: "macro.running", macro_id: "system_on", name: "System On", count: 1,
  step_index: 1, total_steps: 3, step_path: [2, "then", 1], action: "delay", description: "Warming up",
};

beforeEach(() => {
  socket.handlers.length = 0;
  socket.disconnects.length = 0;
  useLogStore.setState({
    triggerSkips: {},
    triggerRuns: {},
    macroSkips: {},
    triggerPending: {},
    runningMacros: {},
    stepSkips: [],
    lastRun: null,
  });
});

describe("useWebSocket: a fire or a run that did not go ahead", () => {
  it("keeps the trigger's reason, by its code and its sentence", () => {
    renderHook(() => useWebSocket());
    receive(TRIGGER_SKIPPED);
    expect(useLogStore.getState().triggerSkips.trg_dusk).toMatchObject({
      code: "cooldown",
      message: "The trigger's Cooldown had not passed since it last started its macro.",
    });
  });

  it("ends the trigger's wait: a queued fire that was dropped is no longer queued", () => {
    renderHook(() => useWebSocket());
    receive({ type: "trigger.queued", trigger_id: "trg_dusk", queue_position: 1 });
    expect(useLogStore.getState().triggerPending.trg_dusk).toBeTruthy();
    receive({
      ...TRIGGER_SKIPPED,
      reason: "queue_timeout",
      code: "queue_timeout",
      message: "The macro was still running after 300 seconds, so the trigger's queued fire was dropped.",
    });
    expect(useLogStore.getState().triggerPending.trg_dusk).toBeUndefined();
  });

  it("ends a delay a project change dropped, and keeps the reason as the trigger's last run", () => {
    const projectChanged = {
      code: "project_changed",
      message: "The trigger was changed or deleted while its fire waited, so the fire was dropped.",
    };
    renderHook(() => useWebSocket());
    receive({ type: "trigger.pending", trigger_id: "trg_dusk", reason: "delay", wait_seconds: 300 });
    expect(useLogStore.getState().triggerPending.trg_dusk).toBeTruthy();
    receive({ type: "trigger.skipped", trigger_id: "trg_dusk", reason: "project_changed", ...projectChanged });
    receive({
      type: "trigger.completed", trigger_id: "trg_dusk", macro_id: "lights_on",
      macro_name: "Lights On", trigger_type: "event", outcome: "skipped", ...projectChanged,
    });
    const store = useLogStore.getState();
    expect(store.triggerPending.trg_dusk).toBeUndefined();
    expect(store.triggerSkips.trg_dusk).toMatchObject(projectChanged);
    expect(store.triggerRuns.trg_dusk).toMatchObject({ outcome: "skipped", reason: projectChanged });
  });

  it("drops the trigger's reason when it next fires", () => {
    renderHook(() => useWebSocket());
    receive(TRIGGER_SKIPPED);
    receive({ type: "trigger.fired", trigger_id: "trg_dusk", trigger_type: "schedule" });
    expect(useLogStore.getState().triggerSkips.trg_dusk).toBeUndefined();
  });

  it("keeps it across a Fire now, which the trigger's own record does not take", () => {
    renderHook(() => useWebSocket());
    receive(TRIGGER_SKIPPED);
    receive({ type: "trigger.fired", trigger_id: "trg_dusk", trigger_type: "test" });
    expect(useLogStore.getState().triggerSkips.trg_dusk?.code).toBe("cooldown");
  });

  it("keeps the macro's reason, by its code and its sentence", () => {
    renderHook(() => useWebSocket());
    receive(MACRO_SKIPPED);
    expect(useLogStore.getState().macroSkips.lights_on).toMatchObject({
      code: "macro_overlap",
      message: MACRO_SKIPPED.message,
    });
  });

  it("leaves the run it was refused beside alone", () => {
    // Overlap Skip: the refused start comes while the first run is going. It
    // is not a run, so it neither ends that one nor becomes the last run.
    renderHook(() => useWebSocket());
    receive({ type: "macro.started", macro_id: "lights_on", total_steps: 2 });
    receive(MACRO_SKIPPED);
    const store = useLogStore.getState();
    expect(store.runningMacros.lights_on).toBe(1);
    expect(store.lastRun).toBeNull();
  });

  it("drops the macro's reason when it next starts", () => {
    renderHook(() => useWebSocket());
    receive(MACRO_SKIPPED);
    receive({ type: "macro.started", macro_id: "lights_on", total_steps: 2 });
    expect(useLogStore.getState().macroSkips.lights_on).toBeUndefined();
  });

  it("keeps the macro's reason on the trigger's last run when the macro refused the fire", () => {
    renderHook(() => useWebSocket());
    receive({
      type: "trigger.completed", trigger_id: "trg_dusk", macro_id: "lights_on",
      macro_name: "Lights On", trigger_type: "schedule", outcome: "skipped",
      code: "macro_overlap", message: MACRO_SKIPPED.message,
    });
    expect(useLogStore.getState().triggerRuns.trg_dusk).toMatchObject({
      outcome: "skipped",
      reason: { code: "macro_overlap", message: MACRO_SKIPPED.message },
    });
  });

  it("gives a run that started no reason", () => {
    renderHook(() => useWebSocket());
    receive({
      type: "trigger.completed", trigger_id: "trg_dusk", macro_id: "lights_on",
      macro_name: "Lights On", trigger_type: "schedule", outcome: "completed",
    });
    expect(useLogStore.getState().triggerRuns.trg_dusk.reason).toBeUndefined();
  });

  it("forgets both on a dropped connection, which may have missed a fire", () => {
    renderHook(() => useWebSocket());
    receive(TRIGGER_SKIPPED);
    receive(MACRO_SKIPPED);
    act(() => socket.disconnects.forEach((h) => h({ code: 1006, reason: "" })));
    expect(useLogStore.getState().triggerSkips).toEqual({});
    expect(useLogStore.getState().macroSkips).toEqual({});
  });
});

// A step its own setting held back (an Ask for Help inside its Send at most
// every): the run goes on, and the step says it sent nothing, on the run's
// progress, belonging to the step last named as running.
const HELP_HELD_BACK = {
  type: "macro.progress",
  macro_id: "call_help",
  action: "help.request",
  status: "skipped",
  code: "help_cooldown",
  message:
    "Help was asked for less than 300 seconds ago, and this step sends at most once in that time, so no new request was sent.",
};

describe("useWebSocket: a step that did not do its work", () => {
  it("is kept against the step that was running, and the run's last-run record keeps it", () => {
    renderHook(() => useWebSocket());
    receive({ type: "macro.started", macro_id: "call_help", total_steps: 2 });
    receive({
      type: "macro.progress", macro_id: "call_help", step_index: 1, total_steps: 2,
      step_path: [1], action: "help.request", status: "running", description: "Asking for help",
    });
    receive(HELP_HELD_BACK);
    const said = {
      macroId: "call_help", stepPath: [1], action: "help.request",
      code: "help_cooldown", message: HELP_HELD_BACK.message,
    };
    expect(useLogStore.getState().stepSkips).toMatchObject([said]);

    receive({ type: "macro.completed", macro_id: "call_help", outcome: "completed", failed_steps: 0 });
    const lastRun = useLogStore.getState().lastRun;
    expect(lastRun?.status).toBe("completed");
    expect(lastRun?.stepSkips).toMatchObject([said]);
  });

  it("inside a conditional's branch, belongs to the step's place in the tree", () => {
    renderHook(() => useWebSocket());
    receive({ type: "macro.started", macro_id: "call_help", total_steps: 3 });
    receive({
      type: "macro.progress", macro_id: "call_help", step_index: 2, total_steps: 3,
      step_path: [2], action: "conditional", status: "running", description: "If",
    });
    receive({
      type: "macro.progress", macro_id: "call_help", step_index: 0, total_steps: 1,
      step_path: [2, "then", 0], action: "help.request", status: "running", description: "Asking for help",
    });
    receive(HELP_HELD_BACK);
    expect(useLogStore.getState().stepSkips).toMatchObject([
      { macroId: "call_help", stepPath: [2, "then", 0] },
    ]);
  });

  it("is forgotten when the next run starts", () => {
    renderHook(() => useWebSocket());
    receive({ type: "macro.started", macro_id: "call_help", total_steps: 1 });
    receive(HELP_HELD_BACK);
    receive({ type: "macro.completed", macro_id: "call_help", outcome: "completed", failed_steps: 0 });
    receive({ type: "macro.started", macro_id: "call_help", total_steps: 1 });
    expect(useLogStore.getState().stepSkips).toEqual([]);
  });
});

// Every step result a run reports is kept with the macro and the place in its
// tree it belongs to. Filed by its bare index, a failure inside a branch, or in
// a macro a Run Macro step called, named the wrong step of the macro on screen.
describe("useWebSocket: where a step's result belongs", () => {
  function running(macroId: string, stepIndex: number, stepPath: unknown[], action: string) {
    receive({
      type: "macro.progress", macro_id: macroId, step_index: stepIndex, total_steps: 3,
      step_path: stepPath, action, status: "running", description: action,
    });
  }

  it("a failure inside a conditional's branch, at its place in the tree", () => {
    renderHook(() => useWebSocket());
    receive({ type: "macro.started", macro_id: "system_on", total_steps: 3 });
    running("system_on", 2, [2], "conditional");
    running("system_on", 0, [2, "then", 0], "device.command");
    receive({
      type: "macro.step_error", macro_id: "system_on", call_chain: ["system_on"],
      step_index: 0, total_steps: 1, action: "device.command", error: "x", message: "Projector is offline.",
    });
    expect(useLogStore.getState().stepErrors).toMatchObject([
      { macroId: "system_on", stepPath: [2, "then", 0], message: "Projector is offline." },
    ]);
  });

  it("a failure in a called macro, as that macro's step; the caller's own, as its", () => {
    renderHook(() => useWebSocket());
    receive({ type: "macro.started", macro_id: "system_on", total_steps: 3 });
    running("system_on", 1, [1], "macro");
    receive({ type: "macro.started", macro_id: "projector_on", total_steps: 1 });
    running("projector_on", 0, [0], "device.command");
    receive({
      type: "macro.step_error", macro_id: "projector_on", call_chain: ["projector_on", "system_on"],
      step_index: 0, total_steps: 1, action: "device.command", error: "x", message: "Projector is offline.",
    });
    receive({ type: "macro.completed", macro_id: "projector_on", outcome: "failed", failed_steps: 1 });
    receive({
      type: "macro.step_error", macro_id: "system_on", call_chain: ["system_on"],
      step_index: 1, total_steps: 3, action: "macro", error: "y", message: "Projector On failed.",
    });
    expect(useLogStore.getState().stepErrors).toMatchObject([
      { macroId: "projector_on", stepPath: [0] },
      { macroId: "system_on", stepPath: [1] },
    ]);
  });

  it("a condition's answer and a group's results, at their step", () => {
    renderHook(() => useWebSocket());
    receive({ type: "macro.started", macro_id: "system_on", total_steps: 3 });
    running("system_on", 2, [2], "conditional");
    running("system_on", 0, [2, "then", 0], "conditional");
    receive({
      type: "macro.progress", macro_id: "system_on", action: "conditional", status: "evaluated",
      condition_result: true, branch: "then", condition_key: "var.x", condition_operator: "eq", actual_value: 1,
    });
    running("system_on", 1, [2, "then", 1], "group.command");
    receive({
      type: "macro.progress", macro_id: "system_on", action: "group.command", status: "group_complete",
      group: "displays", command: "power_on", device_results: [],
    });
    const store = useLogStore.getState();
    expect(store.conditionalResults).toMatchObject([{ macroId: "system_on", stepPath: [2, "then", 0] }]);
    expect(store.groupResults).toMatchObject([{ macroId: "system_on", stepPath: [2, "then", 1] }]);
  });
});

describe("useWebSocket: a macro already running when the Programmer connects", () => {
  it("shows the run and the step it is on", () => {
    renderHook(() => useWebSocket());
    receive(RUNNING);
    const store = useLogStore.getState();
    expect(store.runningMacros).toEqual({ system_on: 1 });
    expect(store.macroProgress).toMatchObject({
      macroId: "system_on", status: "running", stepIndex: 1, totalSteps: 3, activeStepPath: [2, "then", 1],
    });
  });

  it("shows a run that has not reached a step yet as running", () => {
    renderHook(() => useWebSocket());
    const { step_path: _path, action: _action, description: _words, ...unstepped } = RUNNING;
    receive({ ...unstepped, step_index: 0 });
    expect(useLogStore.getState().macroProgress).toMatchObject({
      macroId: "system_on", status: "running", stepIndex: null, totalSteps: 3,
    });
  });

  it("counts every run of it to its end", () => {
    renderHook(() => useWebSocket());
    receive({ ...RUNNING, count: 2 });
    receive({ type: "macro.completed", macro_id: "system_on", outcome: "completed" });
    expect(useLogStore.getState().runningMacros).toEqual({ system_on: 1 });
    receive({ type: "macro.completed", macro_id: "system_on", outcome: "completed" });
    expect(useLogStore.getState().runningMacros).toEqual({});
  });

  it("gives no length for a run whose start it did not see", () => {
    renderHook(() => useWebSocket());
    receive(RUNNING);
    receive({ type: "macro.completed", macro_id: "system_on", outcome: "completed" });
    expect(useLogStore.getState().lastRun).toMatchObject({ status: "completed", startedAt: 0, duration: 0 });
  });
});
