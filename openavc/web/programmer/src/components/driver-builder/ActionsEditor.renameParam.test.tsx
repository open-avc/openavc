import { describe, it, expect } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";

// An action's own input fields (Override input fields) are renamed by the same
// rule as a command's: a sibling that follows the renamed one follows it under
// its new name.

import type { DriverActionDef, DriverDefinition } from "../../api/types";
import { ActionsEditor } from "./ActionsEditor";

const ACTION = {
  id: "set_button",
  kind: "command",
  command: "set_block",
  params: {
    block: { type: "child_id", child_type: "block" },
    control: { type: "string", options_from: { param: "block", source: "child_schema" } },
    value: { type: "string", type_from: { param: "control" } },
  },
} as unknown as DriverActionDef;

const DRAFT = {
  id: "acme_widget",
  name: "Acme Widget",
  manufacturer: "Acme",
  category: "utility",
  transport: "tcp",
  child_entity_types: { block: { label: "Block", id_format: { type: "string" }, state_variables: {} } },
  commands: { set_block: { label: "Set Block", send: "SET {block} {control} {value}\r" } },
  actions: [ACTION],
} as unknown as DriverDefinition;

let latest: DriverDefinition | null = null;

function Host() {
  const [draft, setDraft] = useState(DRAFT);
  latest = draft;
  return <ActionsEditor draft={draft} onUpdate={(partial) => setDraft((d) => ({ ...d, ...partial }))} />;
}

describe("renaming an action's overridden input field another follows", () => {
  it("carries Input Type Follows to the new name", () => {
    render(<Host />);
    fireEvent.click(screen.getByText("set_button"));
    const name = screen.getAllByDisplayValue("control").find((el) => el.tagName === "INPUT")!;
    fireEvent.change(name, { target: { value: "knob" } });
    fireEvent.blur(name);
    const params = (latest?.actions ?? [])[0].params ?? {};
    expect(Object.keys(params)).toEqual(["block", "knob", "value"]);
    expect(params.value.type_from).toEqual({ param: "knob" });
  });
});
