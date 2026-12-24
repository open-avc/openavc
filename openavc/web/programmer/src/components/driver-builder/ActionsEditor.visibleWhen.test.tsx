import { describe, it, expect } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";

// An action's visibility can hold more than the editor shows: both groups
// (the editor shows ANY), or a key of the block's own beside its group. Every
// edit keeps what it does not show, the picker cannot fold it away, and the
// editor says it is there.

import type { DriverActionDef, DriverDefinition } from "../../api/types";
import { ActionsEditor } from "./ActionsEditor";

const POWER_ON = { key: "power", value: "on" };
const HDMI = { key: "input", value: "hdmi" };
const UNMUTED = { key: "mute", operator: "falsy" };

function draftWith(visible_when: unknown): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    manufacturer: "Acme",
    category: "utility",
    transport: "tcp",
    commands: { wipe: { label: "Wipe", send: "WIPE" } },
    actions: [{ id: "wipe_button", kind: "command", command: "wipe", visible_when } as DriverActionDef],
  } as unknown as DriverDefinition;
}

let latest: DriverDefinition | null = null;

function Host({ initial }: { initial: DriverDefinition }) {
  const [draft, setDraft] = useState(initial);
  latest = draft;
  return <ActionsEditor draft={draft} onUpdate={(partial) => setDraft((d) => ({ ...d, ...partial }))} />;
}

function openCard(visible_when: unknown) {
  render(<Host initial={draftWith(visible_when)} />);
  fireEvent.click(screen.getByText("wipe_button"));
}

const visibleWhen = () => ((latest?.actions ?? [])[0] as { visible_when?: unknown }).visible_when;
const keyInputs = () => screen.getAllByPlaceholderText("state key, e.g. power") as HTMLInputElement[];
const modePicker = () => screen.getByDisplayValue(/Show when ANY|Show when ALL|Show when a condition/) as HTMLSelectElement;
const option = (value: string) =>
  [...modePicker().options].find((o) => o.value === value) as HTMLOptionElement;

describe("an action's visibility with both groups", () => {
  const both = { any: [POWER_ON, HDMI], all: [UNMUTED] };

  it("keeps the ALL group when a shown condition is edited", () => {
    openCard(both);
    fireEvent.change(keyInputs()[0], { target: { value: "lamp" } });
    expect(visibleWhen()).toEqual({ any: [{ key: "lamp", value: "on" }, HDMI], all: [UNMUTED] });
  });

  it("keeps it when a condition is added", () => {
    openCard(both);
    fireEvent.click(screen.getByText("+ Add Condition"));
    expect(visibleWhen()).toEqual({ any: [POWER_ON, HDMI, { key: "" }], all: [UNMUTED] });
  });

  it("keeps it when a condition is removed", () => {
    openCard(both);
    fireEvent.click(screen.getAllByTitle("Remove condition")[1]);
    expect(visibleWhen()).toEqual({ any: [POWER_ON], all: [UNMUTED] });
  });

  it("offers no switch that would drop or overwrite the ALL group", () => {
    openCard(both);
    expect(option("all").disabled).toBe(true);
    expect(option("single").disabled).toBe(true);
    expect(option("always").disabled).toBe(false);
  });

  it("says the editor shows one group", () => {
    openCard(both);
    expect(screen.getByText(/This condition uses both groups; the editor shows one\./)).toBeTruthy();
  });

  it("still lets the whole condition go with Always show", () => {
    openCard(both);
    fireEvent.change(modePicker(), { target: { value: "always" } });
    expect(visibleWhen()).toBeUndefined();
  });
});

describe("an action's visibility with a key beside its group", () => {
  const beside = { ...UNMUTED, any: [POWER_ON, HDMI] };

  it("keeps the key's own comparison when a shown condition is edited", () => {
    openCard(beside);
    fireEvent.change(keyInputs()[1], { target: { value: "source" } });
    expect(visibleWhen()).toEqual({ ...UNMUTED, any: [POWER_ON, { key: "source", value: "hdmi" }] });
  });

  it("keeps it across a switch between the groups", () => {
    openCard(beside);
    fireEvent.change(modePicker(), { target: { value: "all" } });
    expect(visibleWhen()).toEqual({ ...UNMUTED, all: [POWER_ON, HDMI] });
  });

  it("offers no switch to one condition, which would drop it", () => {
    openCard(beside);
    expect(option("single").disabled).toBe(true);
    expect(option("all").disabled).toBe(false);
  });

  it("says which key it compares beside the group", () => {
    openCard(beside);
    expect(screen.getByText(/This condition also compares mute beside its group/)).toBeTruthy();
  });
});

describe("an action's visibility the editor shows whole", () => {
  it("says nothing more and offers every switch", () => {
    openCard({ any: [POWER_ON, HDMI] });
    expect(screen.queryByText(/the editor shows/)).toBeNull();
    expect([...modePicker().options].every((o) => !o.disabled)).toBe(true);
  });
});

describe("removing a group's last condition", () => {
  it("leaves no empty group, which a save refuses", () => {
    openCard({ any: [POWER_ON] });
    fireEvent.click(screen.getByTitle("Remove condition"));
    expect(visibleWhen()).toBeUndefined();
  });

  it("leaves the parts it did not show", () => {
    openCard({ any: [POWER_ON], all: [UNMUTED] });
    fireEvent.click(screen.getByTitle("Remove condition"));
    expect(visibleWhen()).toEqual({ all: [UNMUTED] });
  });

  it("leaves a key beside the group as the one condition", () => {
    openCard({ ...UNMUTED, all: [POWER_ON] });
    fireEvent.click(screen.getByTitle("Remove condition"));
    expect(visibleWhen()).toEqual(UNMUTED);
  });
});

describe("an action's visibility operator", () => {
  const operatorSelect = () => screen.getByLabelText("Operator") as HTMLSelectElement;
  const words = () => [...operatorSelect().options].map((o) => o.textContent);

  it("lists each operator once, in the words the macro editor uses", () => {
    openCard({ key: "level", operator: "gt", value: 5 });
    expect(words()).toEqual([
      "equals", "not equals", "greater than", "less than",
      "greater or equal", "less or equal", "has a value", "is empty or zero",
    ]);
    expect(operatorSelect().value).toBe("gt");
  });

  it("shows another spelling of an operator as written and leaves it until another is picked", () => {
    openCard({ key: "level", operator: "greater_than", value: 5 });
    expect(operatorSelect().selectedOptions[0].textContent).toBe("greater than (greater_than)");
    fireEvent.change(keyInputs()[0], { target: { value: "lamp" } });
    expect(visibleWhen()).toEqual({ key: "lamp", operator: "greater_than", value: 5 });
    fireEvent.change(operatorSelect(), { target: { value: "lte" } });
    expect(visibleWhen()).toEqual({ key: "lamp", operator: "lte", value: 5 });
  });

  it("asks for no value under an operator that reads none", () => {
    openCard({ key: "level", operator: "gt", value: 5 });
    fireEvent.change(operatorSelect(), { target: { value: "truthy" } });
    expect(visibleWhen()).toEqual({ key: "level", operator: "truthy" });
    expect(screen.queryByPlaceholderText("value")).toBeNull();
  });
});
