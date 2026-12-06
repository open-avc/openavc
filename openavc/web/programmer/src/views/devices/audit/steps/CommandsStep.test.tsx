import { describe, it, expect, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import type { AuditCommandTrial, AuditSessionState } from "../../../../api/auditClient";
import { useAuditStore } from "../../../../store/auditStore";
import { CommandsStep } from "./CommandsStep";

// Each time a command was sent, its row names the values it went with as the
// trial's record words them, the server's line. The record's values say
// otherwise here, so a line worded in the browser would show.

function trial(number: number, params: Record<string, unknown>, paramsLine: string): AuditCommandTrial {
  return {
    number, command: "set_volume", label: "Set Volume", params, params_line: paramsLine, attempt: number,
    batch: false, connect_attempt: 0, sent_at: 10, returned_at: 10.1, ends_at: 12, finished_at: 12,
    status: "done", result: null, error: "", error_type: "", watch_error: "",
    traffic: { sent: 1, received: 1, entries: [] }, since_previous: null, extended: 0,
    stopped_early: false, changes: [], already_moving: [], moved: [], device_errors: [], effects: [],
    query: null, refusals: {}, sent_nothing: false, restart: null, drops: [],
    summary: "the device sent 1 reply", answer: null, error_writes: [],
  };
}

function session(trials: AuditCommandTrial[]): AuditSessionState {
  return {
    session_id: "s1",
    status: "active",
    runs: [
      {
        index: 0,
        listen: { active: true },
        settings: null,
        commands: {
          catalog: [
            {
              name: "set_volume", label: "Set Volume", help: "", query: false, query_for: "",
              polled: false, sets: {}, available_offline: false, restarts_device_for: 0,
              needs_input: true, confirm: "", suggested: false, sendable_without_asking: false,
              params: { level: { type: "integer", label: "Level" } },
            },
          ],
          picker_state: {},
          batch: null,
          current: null,
          trials,
          changed: [],
        },
      },
    ],
  } as unknown as AuditSessionState;
}

function openSetVolume() {
  fireEvent.click(screen.getByRole("button", { name: /Set Volume/ }));
}

beforeEach(() => {
  useAuditStore.setState({ session: null });
});

describe("the commands sent", () => {
  it("name their values as the server words them", () => {
    useAuditStore.setState({ session: session([trial(1, { level: null }, "Level None")]) });
    render(<CommandsStep />);
    openSetVolume();
    expect(screen.getByText("(Level None)", { exact: false })).toBeTruthy();
    expect(screen.queryByText(/Level null/)).toBeNull();
    expect(screen.queryByText(/\(\(/)).toBeNull();
  });

  it("say nothing in brackets for a command sent with no values", () => {
    useAuditStore.setState({ session: session([trial(1, {}, "")]) });
    render(<CommandsStep />);
    openSetVolume();
    expect(screen.getByText(/^1\. Set Volume/)).toBeTruthy();
    expect(screen.queryByText(/\(\)/)).toBeNull();
  });
});
