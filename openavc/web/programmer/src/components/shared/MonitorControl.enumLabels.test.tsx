import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A driver's enum may give a choice a label ({value, label}). The monitor's
// "normal is" list offers each choice by the value the device reports, named
// by the driver's label until the author gives it a word of their own.

import { MonitorControl } from "./MonitorControl";

const KEY = "device.lock.front";

function renderForm() {
  const onChange = vi.fn();
  render(
    <MonitorControl
      stateKey={KEY}
      declared={{
        label: "Front Panel Lock",
        type: "enum",
        values: [{ value: "lock_on", label: "Locked" }, { value: "lock_off", label: "Unlocked" }, "partial"],
      }}
      monitors={[{ key: KEY, type: "enum" }]}
      onChange={onChange}
      open
    />,
  );
  return onChange;
}

describe("A monitor on an enum whose choices carry labels", () => {
  it("offers each choice by its value, named by its label", () => {
    renderForm();
    expect(screen.queryByText(/object Object/)).toBeNull();
    expect(screen.getByText("Locked")).toBeTruthy();
    expect(screen.getByText("lock_on")).toBeTruthy();
    expect(screen.getByText("partial", { selector: "span" })).toBeTruthy();
  });

  it("marks a choice normal under the value the device reports", () => {
    const onChange = renderForm();
    fireEvent.click(screen.getByRole("checkbox", { name: "Locked" }));
    const [monitors] = onChange.mock.calls.at(-1)!;
    const states = monitors.find((m: { key: string }) => m.key === KEY).states;
    expect(Object.keys(states)).toEqual(["lock_on"]);
    expect(states.lock_on.normal).toBe(true);
  });
});
