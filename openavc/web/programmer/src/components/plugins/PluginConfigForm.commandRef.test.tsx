import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

// A command_ref setting is a dropdown of the commands of the device a field
// beside it names (`device_field`, else `device_id`), at the top level and
// in a group as in a list's row.

vi.mock("../shared/RefPickers", () => ({
  MacroRefPicker: () => null,
  DeviceRefPicker: () => null,
  CommandRefPicker: ({ value, deviceId }: { value: string; deviceId: string }) => (
    <div data-testid="command-picker">{`${deviceId}:${value}`}</div>
  ),
}));

import { SchemaFormRenderer } from "./PluginConfigForm";
import type { SchemaField } from "../../api/types";

function renderForm(schema: Record<string, unknown>, values: Record<string, unknown>) {
  render(
    <SchemaFormRenderer
      schema={schema as Record<string, SchemaField>}
      values={values}
      onChange={vi.fn()}
    />,
  );
}

describe("a command setting outside a list", () => {
  it("lists the commands of the device the field beside it names", () => {
    renderForm(
      {
        target: { type: "device_ref", label: "Device" },
        command: { type: "command_ref", label: "Command", device_field: "target" },
      },
      { target: "proj1", command: "power_on" },
    );

    expect(screen.getByTestId("command-picker").textContent).toBe("proj1:power_on");
    expect(screen.getByText("Command")).toBeTruthy();
  });

  it("reads device_id beside it when it names no field, inside a group too", () => {
    renderForm(
      {
        startup: {
          type: "group",
          label: "Startup",
          fields: {
            device_id: { type: "device_ref", label: "Device" },
            command: { type: "command_ref", label: "Command" },
          },
        },
      },
      { startup: { device_id: "proj2", command: "input_hdmi" } },
    );

    expect(screen.getByTestId("command-picker").textContent).toBe("proj2:input_hdmi");
  });
});
