import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

/**
 * The Ask for Help and Wait Until forms show a step the way it runs: their
 * choices, defaults and limits are the server's table of what each step takes
 * (STEP_FIELDS, generated from core/macro_validation.py). A step written by
 * the assistant or by hand can hold any urgency an alert carries, or a word
 * this release does not know, and the form says what the step will do with it.
 */

const mocks = vi.hoisted(() => ({
  projectState: {
    project: { devices: [], device_groups: [], variables: [], ui: { pages: [] } },
  },
  connectionState: { liveState: {} as Record<string, unknown>, connected: true },
}));

vi.mock("../../api/restClient", () => ({
  getDevice: vi.fn(async () => ({})),
  listPlugins: vi.fn(async () => []),
}));

vi.mock("../../store/projectStore", () => {
  const state = mocks.projectState;
  return {
    useProjectStore: Object.assign(
      (selector: (s: unknown) => unknown) => selector(state),
      { getState: () => state },
    ),
  };
});

vi.mock("../../store/connectionStore", () => {
  const state = mocks.connectionState;
  return {
    useConnectionStore: Object.assign(
      (selector: (s: unknown) => unknown) => selector(state),
      { getState: () => state },
    ),
  };
});

import { StepEditor } from "./StepEditor";
import { STEP_FIELDS } from "../../api/projectValues.gen";
import type { MacroStep } from "../../api/types";

const HELP = STEP_FIELDS["help.request"];
const SET_VARIABLE = STEP_FIELDS["state.set"];

function renderStep(step: MacroStep) {
  render(<StepEditor step={step} macros={[]} currentMacroId="m1" onChange={vi.fn()} />);
}

function urgency(): HTMLSelectElement {
  return screen.getByLabelText("Urgency") as HTMLSelectElement;
}

describe("the Ask for Help form", () => {
  it("offers every urgency the step sends, in the table's order", () => {
    renderStep({ action: "help.request" });
    expect([...urgency().options].map((o) => o.value)).toEqual([...HELP.severity.words]);
  });

  it("shows a step holding error as error, not as the lowest urgency", () => {
    renderStep({ action: "help.request", severity: "error" });
    expect(urgency().value).toBe("error");
  });

  it("shows an urgency this release does not know as the one it is sent as", () => {
    renderStep({ action: "help.request", severity: "loud" });
    expect(urgency().value).toBe(HELP.severity.default);
  });

  it("shows a blank urgency as the one it is sent as", () => {
    renderStep({ action: "help.request" });
    expect(urgency().value).toBe(HELP.severity.default);
  });

  it("shows a blank cooldown as the step's own", () => {
    renderStep({ action: "help.request" });
    expect((screen.getByLabelText("Send at most every") as HTMLInputElement).value).toBe(
      String(HELP.cooldown.default),
    );
  });

  it("takes no longer a message than the step sends", () => {
    renderStep({ action: "help.request" });
    expect((screen.getByLabelText("Message") as HTMLInputElement).maxLength).toBe(HELP.message.most);
  });
});

describe("the Wait Until form", () => {
  const step = (on_timeout: string): MacroStep => ({
    action: "wait_until",
    condition: { key: "var.ready", operator: "truthy" },
    timeout: 10,
    on_timeout,
  });

  it("shows a timeout word this release does not know as the one it runs as", () => {
    renderStep(step("retry"));
    expect(STEP_FIELDS.wait_until.on_timeout.default).toBe("fail");
    expect((screen.getByLabelText("Fail the macro") as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText("Continue anyway") as HTMLInputElement).checked).toBe(false);
  });

  it("offers each word a timeout takes", () => {
    renderStep(step("continue"));
    expect((screen.getByLabelText("Continue anyway") as HTMLInputElement).checked).toBe(true);
  });
});

describe("the Set Variable form", () => {
  it("does not offer a key the step refuses to set", () => {
    mocks.connectionState.liveState = {
      "system.version": "1.0",
      "device.acme_widget.power": "on",
    };
    renderStep({ action: "state.set" });
    fireEvent.click(screen.getByText("Select variable or control..."));
    expect(SET_VARIABLE.key.refuses).toContain("system.");
    expect(screen.queryByText("version")).toBeNull();
    expect(screen.getByText("power")).toBeTruthy();
    mocks.connectionState.liveState = {};
  });
});
