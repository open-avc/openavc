import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A reply rule that writes a child (child_set, child_list) may set any of
// the child's variables, and every child has online, label and the offline
// pair whether its type declares them or not: the platform accepts each.
// The property select offers them after the type's own, so a rule reporting
// a zone's presence shows the property it writes.

import { ResponseBuilder } from "./ResponseBuilder";
import type { DriverResponseDef } from "../../api/types";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

const RESERVED = ["online", "label", "offline_reason", "offline_detail"];

function draft(response: Partial<DriverResponseDef>): DriverDraft {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    state_variables: {},
    child_entity_types: {
      zone: {
        id_format: { type: "integer", min: 1, max: 4 },
        state_variables: { mute: { type: "boolean" } },
      },
    },
    commands: {},
    responses: [{ match: "Z(\\d+) (\\w+)", ...response }],
    polling: {},
  } as unknown as DriverDraft;
}

/** The property selects: each one's first option is the "Select property..."
 *  prompt. */
const propertySelects = () =>
  Array.from(document.querySelectorAll("select")).filter(
    (s) => s.querySelector("option")?.textContent === "Select property...",
  ) as HTMLSelectElement[];
const optionValues = (el: HTMLSelectElement) =>
  Array.from(el.querySelectorAll("option")).map((o) => o.value);

describe("a reply rule writing a child", () => {
  it("shows a child_set entry writing the child's online, and offers every property", () => {
    render(
      <ResponseBuilder
        draft={draft({ child_set: [{ type: "zone", id: "$1", state: { online: "$2" } }] })}
        onUpdate={vi.fn()}
      />,
    );
    const [select] = propertySelects();
    expect(select.value).toBe("online");
    expect(optionValues(select)).toEqual(["", "mute", ...RESERVED]);
  });

  it("adds a child_set property the type does not declare once its own are used", () => {
    const onUpdate = vi.fn();
    render(
      <ResponseBuilder
        draft={draft({ child_set: [{ type: "zone", id: "$1", state: { mute: "$2" } }] })}
        onUpdate={onUpdate}
      />,
    );
    fireEvent.click(screen.getByText("+ Property"));
    const responses = onUpdate.mock.calls.at(-1)?.[0].responses as DriverResponseDef[];
    expect(Object.keys((responses[0].child_set as { state: object }[])[0].state)).toEqual([
      "mute",
      "online",
    ]);
  });

  it("shows a child_list item writing the child's label, and offers every property", () => {
    render(
      <ResponseBuilder
        draft={draft({
          match: "NAMES (.*)",
          child_list: {
            type: "zone",
            group: 1,
            element: "(\\w+)",
            start: 1,
            state: { label: "$1" },
          },
        } as Partial<DriverResponseDef>)}
        onUpdate={vi.fn()}
      />,
    );
    const [select] = propertySelects();
    expect(select.value).toBe("label");
    expect(optionValues(select)).toEqual(["", "mute", ...RESERVED]);
  });
});
