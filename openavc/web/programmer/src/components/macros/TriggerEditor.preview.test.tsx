import { describe, it, expect, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";

// "Evaluated now" answers with the runtime's rule: a device reporting "ON"
// meets a condition written "on", as the trigger engine decides. It used to
// compare with JavaScript ==, and said the trigger would not fire.

import { ConditionPreview } from "./TriggerEditor";
import { useConnectionStore } from "../../store/connectionStore";
import type { TriggerCondition } from "../../api/types";

beforeEach(() => {
  useConnectionStore.setState({
    connected: true,
    liveState: { "device.proj.power": "ON", "device.proj.lamp_hours": "1200" },
  });
});

describe("Evaluated now", () => {
  it("passes a condition the runtime passes", () => {
    render(
      <ConditionPreview
        conditions={[
          { key: "device.proj.power", operator: "eq", value: "on" },
          { key: "device.proj.lamp_hours", operator: "gte", value: 1000 },
        ]}
      />,
    );
    expect(screen.getByText(/Evaluated now: ALL TRUE/)).toBeTruthy();
  });

  it("fails a condition on a value not reported yet", () => {
    render(<ConditionPreview conditions={[{ key: "device.proj.input", operator: "ne", value: "hdmi1" }]} />);
    expect(screen.getByText(/Evaluated now: FALSE/)).toBeTruthy();
  });

  it("fails a guard with a group, whose key holds, as the trigger engine never fires it", () => {
    const grouped = {
      key: "device.proj.power", operator: "eq", value: "on",
      any: [{ key: "device.proj.lamp_hours", operator: "gte", value: 1000 }],
    } as TriggerCondition;
    render(<ConditionPreview conditions={[grouped]} />);
    expect(screen.getByText(/Evaluated now: FALSE/)).toBeTruthy();
  });

  it("fails a guard with a group on what fired the trigger, without waiting for the fire", () => {
    const grouped = {
      key: "trigger.new_value", operator: "eq", value: "on",
      all: [{ key: "device.proj.power", operator: "eq", value: "on" }],
    } as TriggerCondition;
    render(<ConditionPreview conditions={[grouped]} />);
    expect(screen.getByText(/Evaluated now: FALSE/)).toBeTruthy();
  });
});
