import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConfigSchemaEditor } from "./ConfigSchemaEditor";
import type { DriverDefinition } from "../../api/types";

// A config field's Type picker offers the contract's config field types
// (CONFIG_FIELD_TYPES in types.gen.ts) but a table, whose columns this editor
// does not edit. A loaded table field shows its own type beside them rather
// than reading as String, the picker's first choice.

const OFFERED = [
  "string=String",
  "text=Text (multi-line)",
  "integer=Integer",
  "number=Number",
  "float=Float",
  "boolean=Boolean",
  "enum=Enum (dropdown)",
];

function draft(field: Record<string, unknown>): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    default_config: {},
    config_schema: { zones: { label: "Zones", ...field } },
  } as unknown as DriverDefinition;
}

/** The open field's Type picker: the select offering Boolean. */
function typePicker(): HTMLSelectElement {
  return Array.from(document.querySelectorAll("select")).find((s) =>
    Array.from(s.options).some((o) => o.value === "boolean"),
  ) as HTMLSelectElement;
}
const optionTexts = (el: HTMLSelectElement) =>
  Array.from(el.options).map((o) => `${o.value}=${o.text}`);

describe("ConfigSchemaEditor: a field's Type picker", () => {
  it("offers every config field type but a table", async () => {
    render(<ConfigSchemaEditor draft={draft({ type: "integer" })} onUpdate={vi.fn()} />);
    await userEvent.click(screen.getByText("zones"));
    expect(optionTexts(typePicker())).toEqual(OFFERED);
    expect(typePicker().value).toBe("integer");
  });

  it("shows a loaded table field as a table, not String", async () => {
    render(
      <ConfigSchemaEditor
        draft={draft({ type: "table", columns: { name: { type: "string", label: "Name" } } })}
        onUpdate={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByText("zones"));
    expect(optionTexts(typePicker())).toEqual(["table=table", ...OFFERED]);
    expect(typePicker().value).toBe("table");
  });
});
