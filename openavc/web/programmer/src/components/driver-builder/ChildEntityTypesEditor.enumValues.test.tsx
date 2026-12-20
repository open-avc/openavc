import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A child type's enum property lists its choices the way a device's own state
// variable does: each a value with an optional label, and editing one choice
// leaves the others as the driver wrote them.

import { ChildEntityTypesEditor } from "./ChildEntityTypesEditor";
import type { DriverDefinition } from "../../api/types";

function draft(): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    manufacturer: "Acme",
    category: "utility",
    version: "1.0.0",
    transport: "tcp",
    state_variables: {},
    child_entity_types: {
      zone: {
        label: "Zone",
        state_variables: {
          mode: { type: "enum", values: [{ value: "a", label: "Auto" }, "manual"] },
        },
      },
    },
  };
}

function open() {
  const onUpdate = vi.fn();
  render(<ChildEntityTypesEditor draft={draft()} onUpdate={onUpdate} />);
  return onUpdate;
}

function written(onUpdate: ReturnType<typeof vi.fn>) {
  return onUpdate.mock.calls.at(-1)?.[0].child_entity_types.zone.state_variables.mode.values;
}

describe("a child type's enum property in the Driver Builder", () => {
  it("shows each choice as its value and its label", () => {
    open();
    expect(screen.queryByDisplayValue(/object Object/)).toBeNull();
    expect(screen.getByDisplayValue("Auto")).toBeTruthy();
    expect(screen.getByDisplayValue("manual")).toBeTruthy();
  });

  it("keeps the other choices' labels when one is edited", () => {
    const onUpdate = open();
    fireEvent.change(screen.getByDisplayValue("manual"), { target: { value: "fixed" } });
    expect(written(onUpdate)).toEqual([{ value: "a", label: "Auto" }, "fixed"]);
  });
});
