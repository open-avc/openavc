import { describe, it, expect, vi } from "vitest";
import { render } from "@testing-library/react";

// A reply mapping's Type picker offers the contract's mapping types (each
// value type but enum: MAPPING_TYPES in types.gen.ts), in the contract's
// order under the value type table's labels, on a text rule's mapping and
// on a JSON rule's field row alike.

import { ResponseBuilder } from "./ResponseBuilder";
import type { DriverResponseDef } from "../../api/types";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

const OFFERED = [
  "string=String",
  "integer=Integer",
  "float=Float",
  "number=Number",
  "boolean=Boolean",
];

function draft(response: DriverResponseDef, levelType = "number"): DriverDraft {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    state_variables: { level: { type: levelType, label: "Level" } },
    commands: {},
    responses: [response],
    polling: {},
  } as unknown as DriverDraft;
}

/** The Type pickers: the selects that offer Boolean. */
const typeSelects = () =>
  Array.from(document.querySelectorAll("select")).filter((s) =>
    Array.from(s.querySelectorAll("option")).some((o) => o.value === "boolean"),
  ) as HTMLSelectElement[];
const optionTexts = (el: HTMLSelectElement) =>
  Array.from(el.querySelectorAll("option")).map((o) => `${o.value}=${o.textContent}`);

describe("a reply mapping's Type picker", () => {
  it("offers the contract's mapping types on a text rule's mapping", () => {
    render(
      <ResponseBuilder
        draft={draft({ match: "LVL (\\S+)", mappings: [{ group: 1, state: "level" }] })}
        onUpdate={vi.fn()}
      />,
    );
    const [select] = typeSelects();
    expect(optionTexts(select)).toEqual(OFFERED);
    expect(select.value).toBe("number");
  });

  it("offers the same on a JSON rule's field row, Number among them", () => {
    render(
      <ResponseBuilder
        draft={draft({ json: true, set: { level: "status.level" } } as DriverResponseDef)}
        onUpdate={vi.fn()}
      />,
    );
    const [select] = typeSelects();
    expect(optionTexts(select)).toEqual(OFFERED);
    expect(select.value).toBe("number");
  });

  it("shows a JSON row read by an enum variable's type as it is, beside them", () => {
    render(
      <ResponseBuilder
        draft={draft({ json: true, set: { level: "status.level" } } as DriverResponseDef, "enum")}
        onUpdate={vi.fn()}
      />,
    );
    const [select] = typeSelects();
    expect(optionTexts(select)).toEqual(["enum=enum", ...OFFERED]);
    expect(select.value).toBe("enum");
  });
});
