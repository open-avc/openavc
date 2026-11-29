import { describe, expect, it } from "vitest";

import type { DriverDefinition } from "../../api/types";
import { validateDriverSafely } from "./validateDriver";

// The Actions editor shows one group of an action's visibility, so Validate
// names an action whose condition holds more: both groups, or a key of its
// own beside its group. The file is valid; nothing is refused.

function draft(visible_when: unknown): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    manufacturer: "Acme",
    category: "utility",
    version: "1.0.0",
    author: "Acme",
    description: "An Acme widget.",
    transport: "tcp",
    commands: { wipe: { label: "Wipe", send: "WIPE" } },
    actions: [{ id: "wipe_button", kind: "command", command: "wipe", visible_when }],
  } as unknown as DriverDefinition;
}

const notes = (d: DriverDefinition) =>
  validateDriverSafely(d, [], d.id)
    .filter((i) => i.field === "actions")
    .map((i) => [i.severity, i.message]);

const POWER_ON = { key: "power", value: "on" };

describe("Validate on an action's visibility", () => {
  it("says a condition uses both groups and the editor shows one", () => {
    expect(notes(draft({ any: [POWER_ON], all: [{ key: "mute", operator: "falsy" }] }))).toEqual([
      ["warning", 'Action "wipe_button": this condition uses both groups; the editor shows one. The action shows only while both hold.'],
    ]);
  });

  it("names the key a condition compares beside its group", () => {
    expect(notes(draft({ key: "mute", operator: "falsy", all: [POWER_ON] }))).toEqual([
      ["warning", 'Action "wipe_button": this condition also compares mute beside its group; the editor shows the group. The action shows only while both hold.'],
    ]);
  });

  it("says nothing about a condition the editor shows whole", () => {
    expect(notes(draft({ any: [POWER_ON] }))).toEqual([]);
    expect(notes(draft(POWER_ON))).toEqual([]);
    expect(notes(draft(undefined))).toEqual([]);
  });
});
