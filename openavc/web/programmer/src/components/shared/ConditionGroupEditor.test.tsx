import { describe, it, expect } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";

// A condition can hold more than the editor shows: both groups (the editor
// shows AND), or a key of the condition's own beside its group. Every edit
// keeps what it does not show, the AND/OR switch cannot write over it, and
// the editor says it is there.

import { ConditionGroupEditor, type ConditionGroup } from "./ConditionGroupEditor";

const TAB_1 = { key: "var.tab", operator: "eq", value: 1 };
const MODE_1 = { key: "var.mode", operator: "eq", value: 1 };
const LAMP_ON = { key: "var.lamp", operator: "eq", value: "on" };
const LAMP_WARM = { key: "var.lamp", operator: "eq", value: "warm" };
const BLANK = { key: "", operator: "truthy" };

let latest: ConditionGroup | undefined;

function Host({ initial }: { initial: ConditionGroup }) {
  const [value, setValue] = useState<ConditionGroup | undefined>(initial);
  latest = value;
  return <ConditionGroupEditor value={value} onChange={setValue} required />;
}

function open(initial: unknown) {
  latest = undefined;
  render(<Host initial={initial as ConditionGroup} />);
}

const operatorPickers = () =>
  screen.getAllByRole("option", { name: "equals" }).map((o) => o.closest("select") as HTMLSelectElement);
const removeButtons = () => screen.getAllByTitle("Remove condition");
const modeButton = (name: "AND" | "OR") => screen.getByRole("button", { name }) as HTMLButtonElement;

describe("a condition with both groups", () => {
  const both = { all: [TAB_1, MODE_1], any: [LAMP_ON, LAMP_WARM] };

  it("keeps the OR group when a shown condition is edited", () => {
    open(both);
    fireEvent.change(operatorPickers()[0], { target: { value: "ne" } });
    expect(latest).toEqual({ all: [{ ...TAB_1, operator: "ne" }, MODE_1], any: [LAMP_ON, LAMP_WARM] });
  });

  it("keeps it when a condition is added", () => {
    open(both);
    fireEvent.click(screen.getByText("+ Add condition"));
    expect(latest).toEqual({ all: [TAB_1, MODE_1, BLANK], any: [LAMP_ON, LAMP_WARM] });
  });

  it("stays a group when one shown condition is left", () => {
    open(both);
    fireEvent.click(removeButtons()[0]);
    expect(latest).toEqual({ all: [MODE_1], any: [LAMP_ON, LAMP_WARM] });
  });

  it("leaves the OR group when the last shown condition is removed", () => {
    open({ all: [TAB_1], any: [LAMP_ON, LAMP_WARM] });
    fireEvent.click(removeButtons()[0]);
    expect(latest).toEqual({ any: [LAMP_ON, LAMP_WARM] });
  });

  it("cannot switch the shown group onto the OR group", () => {
    open(both);
    expect(modeButton("OR").disabled).toBe(true);
    fireEvent.click(modeButton("OR"));
    expect(latest).toEqual(both);
  });

  it("says there is an OR group it does not show", () => {
    open(both);
    expect(
      screen.getByText("This condition also has an OR group, which this editor does not show. Editing here keeps it as written."),
    ).toBeTruthy();
  });
});

describe("a key beside a group", () => {
  const keyed = { ...TAB_1, any: [LAMP_ON, LAMP_WARM] };

  it("keeps the key when a condition is removed", () => {
    open(keyed);
    fireEvent.click(removeButtons()[0]);
    expect(latest).toEqual({ ...TAB_1, any: [LAMP_WARM] });
  });

  it("keeps it when AND and OR are switched, writing one group", () => {
    open(keyed);
    fireEvent.click(modeButton("AND"));
    expect(latest).toEqual({ ...TAB_1, all: [LAMP_ON, LAMP_WARM] });
  });

  it("leaves the key as the one condition when the last shown one is removed", () => {
    open({ ...TAB_1, any: [LAMP_ON] });
    fireEvent.click(removeButtons()[0]);
    expect(latest).toEqual(TAB_1);
  });

  it("says which key it does not show", () => {
    open(keyed);
    expect(
      screen.getByText("This condition also checks var.tab, which this editor does not show. Editing here keeps it as written."),
    ).toBeTruthy();
  });

  it("names both when it holds both", () => {
    open({ ...TAB_1, all: [MODE_1], any: [LAMP_ON] });
    expect(
      screen.getByText(
        "This condition also checks var.tab and has an OR group, which this editor does not show. Editing here keeps them as written.",
      ),
    ).toBeTruthy();
  });
});

describe("a condition with nothing hidden", () => {
  it("writes one condition left in a group as that condition", () => {
    open({ all: [TAB_1, MODE_1] });
    fireEvent.click(removeButtons()[0]);
    expect(latest).toEqual(MODE_1);
  });

  it("switches AND to OR", () => {
    open({ all: [TAB_1, MODE_1] });
    fireEvent.click(modeButton("OR"));
    expect(latest).toEqual({ any: [TAB_1, MODE_1] });
  });

  it("says nothing about parts it does not show", () => {
    open({ all: [TAB_1, MODE_1] });
    expect(screen.queryByText(/which this editor does not show/)).toBeNull();
  });
});
