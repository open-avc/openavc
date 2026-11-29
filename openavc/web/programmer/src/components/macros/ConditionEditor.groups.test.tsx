import { afterEach, describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A macro step's condition, or a trigger's guard, checks one key, operator
// and value. One with an any or all group (written by hand or by the AI)
// fails its step or never fires, and the editor shows nothing of the group,
// so it says so beside the condition and offers to remove the group.

import { ConditionEditor } from "./ConditionEditor";
import { TriggerEditor } from "./TriggerEditor";
import { useProjectStore } from "../../store/projectStore";
import type { StepCondition, TriggerCondition, TriggerConfig } from "../../api/types";

afterEach(() => {
  useProjectStore.setState({ project: null });
});

const GROUP = [{ key: "var.b", operator: "eq", value: 1 }];

describe("a macro step's condition with a group", () => {
  it("says the step fails, and removes the group, keeping the rest", () => {
    const onChange = vi.fn();
    const condition = { key: "var.a", operator: "eq", value: 1, any: GROUP } as StepCondition;
    render(<ConditionEditor condition={condition} onChange={onChange} checksOneKey="step" />);
    expect(screen.getByText(
      "This condition has an 'any' group, which a macro step cannot check, so the step fails when it runs.",
    )).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove group" }));
    expect(onChange).toHaveBeenCalledWith({ key: "var.a", operator: "eq", value: 1 });
  });

  it("names both groups", () => {
    const condition = { key: "", operator: "eq", all: GROUP, any: GROUP } as StepCondition;
    render(<ConditionEditor condition={condition} onChange={() => {}} checksOneKey="step" />);
    expect(screen.getByText(
      "This condition has 'all' and 'any' groups, which a macro step cannot check, so the step fails when it runs.",
    )).toBeTruthy();
    expect(screen.getByRole("button", { name: "Remove groups" })).toBeTruthy();
  });

  it("says nothing of a group with no condition in it", () => {
    const condition = { key: "var.a", operator: "eq", value: 1, any: [] } as StepCondition;
    render(<ConditionEditor condition={condition} onChange={() => {}} checksOneKey="step" />);
    expect(screen.queryByRole("button", { name: /Remove group/ })).toBeNull();
  });

  it("says nothing where a group is read, as in a control's visibility", () => {
    const condition = { key: "var.a", operator: "eq", value: 1, any: GROUP } as StepCondition;
    render(<ConditionEditor condition={condition} onChange={() => {}} />);
    expect(screen.queryByRole("button", { name: /Remove group/ })).toBeNull();
  });
});

describe("a trigger's guard with a group", () => {
  it("says the trigger does not fire, and removes the group", () => {
    const onChange = vi.fn();
    const trigger: TriggerConfig = {
      id: "t1", type: "startup", enabled: true,
      conditions: [{ key: "var.a", operator: "eq", value: 1, all: GROUP } as TriggerCondition],
    };
    render(<TriggerEditor trigger={trigger} onChange={onChange} />);
    expect(screen.getByText(
      "This condition has an 'all' group, which a trigger cannot check, so the trigger does not fire.",
    )).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove group" }));
    const [{ conditions }] = onChange.mock.calls[0];
    expect(JSON.parse(JSON.stringify(conditions))).toEqual([{ key: "var.a", operator: "eq", value: 1 }]);
  });
});
