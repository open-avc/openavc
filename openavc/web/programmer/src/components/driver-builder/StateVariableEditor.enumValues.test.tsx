import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// An enum state variable's choices may each carry a label ({value, label}),
// shown in pickers while the value is what the device reports. The editor
// shows each choice as a value and its label, and editing one choice leaves
// the others as the driver wrote them.

import { StateVariableEditor } from "./StateVariableEditor";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

const VALUES = [
  { value: "lock_on", label: "Locked" },
  { value: "lock_off", label: "Unlocked" },
  "partial",
];

function draft(): DriverDraft {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    manufacturer: "Acme",
    category: "utility",
    version: "1.0.0",
    transport: "tcp",
    default_config: {},
    config_schema: {},
    commands: {},
    responses: [],
    polling: {},
    state_variables: {
      front_lock: { type: "enum", label: "Front Panel Lock", values: VALUES },
    },
  };
}

function open() {
  const onUpdate = vi.fn();
  render(<StateVariableEditor draft={draft()} onUpdate={onUpdate} />);
  return onUpdate;
}

function written(onUpdate: ReturnType<typeof vi.fn>) {
  return onUpdate.mock.calls.at(-1)?.[0].state_variables.front_lock.values;
}

describe("an enum state variable's choices in the Driver Builder", () => {
  it("shows each choice as its value and its label", () => {
    open();
    expect(screen.queryByDisplayValue(/object Object/)).toBeNull();
    expect(screen.getByDisplayValue("lock_on")).toBeTruthy();
    expect(screen.getByDisplayValue("Locked")).toBeTruthy();
    expect(screen.getByDisplayValue("Unlocked")).toBeTruthy();
    expect(screen.getByDisplayValue("partial")).toBeTruthy();
  });

  it("keeps the other choices' labels when one is edited", () => {
    const onUpdate = open();
    fireEvent.change(screen.getByDisplayValue("partial"), { target: { value: "half" } });
    expect(written(onUpdate)).toEqual([
      { value: "lock_on", label: "Locked" },
      { value: "lock_off", label: "Unlocked" },
      "half",
    ]);
  });

  it("gives a choice a label", () => {
    const onUpdate = open();
    const labels = screen.getAllByPlaceholderText(/Multi Channel Stereo/);
    fireEvent.change(labels[2], { target: { value: "Partly locked" } });
    expect(written(onUpdate)).toEqual([
      { value: "lock_on", label: "Locked" },
      { value: "lock_off", label: "Unlocked" },
      { value: "partial", label: "Partly locked" },
    ]);
  });
});
