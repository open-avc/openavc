import { describe, it, expect } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";

// An action hands its values to its command as they were picked, and the
// command's own parameter converts them. So an action's input fields offer no
// Scale, Offset or Wire value map, an override copied from the command leaves
// them behind, and one a driver already holds still shows, so it can be
// removed.

import type { DriverActionDef, DriverDefinition, DriverParamDef } from "../../api/types";
import { ActionsEditor } from "./ActionsEditor";

const LEVEL = { type: "number", label: "Level", min: 0, scale: 0.5, offset: 2, map: { "0": "OFF" } };

function draftWith(action: Record<string, unknown>): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    manufacturer: "Acme",
    category: "utility",
    transport: "tcp",
    commands: { set_level: { label: "Set Level", send: "L{level}\r", params: { level: LEVEL } } },
    actions: [{ id: "nudge", kind: "command", command: "set_level", ...action } as unknown as DriverActionDef],
  } as unknown as DriverDefinition;
}

let latest: DriverDefinition;

function Host({ initial }: { initial: DriverDefinition }) {
  const [draft, setDraft] = useState(initial);
  latest = draft;
  return <ActionsEditor draft={draft} onUpdate={(partial) => setDraft((d) => ({ ...d, ...partial }))} />;
}

function opened(action: Record<string, unknown>) {
  render(<Host initial={draftWith(action)} />);
  fireEvent.click(screen.getByText("nudge"));
}

const levelOf = () => ((latest.actions ?? [])[0].params ?? {}).level as DriverParamDef;

describe("an action's own input fields", () => {
  it("are copied from the command without what only the command converts", () => {
    opened({});
    fireEvent.click(screen.getByText("+ Override input fields"));
    expect(levelOf()).toEqual({ type: "number", label: "Level", min: 0 });
    expect(latest.commands?.set_level.params?.level).toEqual(LEVEL);
  });

  it("offer no conversion", () => {
    opened({ params: { level: { type: "number", label: "Level" } } });
    expect(screen.getByDisplayValue("level")).toBeTruthy();
    expect(screen.queryByText("+ Wire value map")).toBeNull();
    expect(screen.queryByPlaceholderText("scale (1)")).toBeNull();
  });

  it("show a map a driver already holds, until it is removed", () => {
    opened({ params: { level: { type: "string", label: "Level", map: { "0": "OFF" } } } });
    expect(screen.getByText(/Wire value map \(value/)).toBeTruthy();
    fireEvent.click(screen.getByPlaceholderText("wire value").parentElement!.querySelector("button")!);
    expect("map" in levelOf()).toBe(false);
    expect(screen.queryByText(/Wire value map/)).toBeNull();
  });
});
