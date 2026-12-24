import { useState } from "react";
import { describe, it, expect } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A response rule's only_when: the operator is picked by the words every other
// condition editor uses, another spelling of one stays as the file wrote it,
// and an operator that reads no value asks for none.

import { ResponseBuilder } from "./ResponseBuilder";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

let latest: DriverDraft;

function Host({ only_when }: { only_when: unknown }) {
  const [draft, setDraft] = useState({
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    state_variables: { level: { type: "integer", label: "Level" } },
    commands: {},
    responses: [{ match: "LVL=(\\d+)", set: { level: "$1" }, only_when }],
    polling: {},
  } as unknown as DriverDraft);
  latest = draft;
  return <ResponseBuilder draft={draft} onUpdate={(partial) => setDraft((d) => ({ ...d, ...partial }))} />;
}

const operator = () => screen.getByLabelText("Operator") as HTMLSelectElement;
const onlyWhen = () => (latest.responses as { only_when?: unknown }[])[0].only_when;

describe("a response rule's condition", () => {
  it("lists each operator once, in words", () => {
    render(<Host only_when={{ key: "level", value: 5 }} />);
    expect([...operator().options].map((o) => o.textContent)).toEqual([
      "equals", "not equals", "greater than", "less than",
      "greater or equal", "less or equal", "has a value", "is empty or zero",
    ]);
    expect(operator().value).toBe("eq");
  });

  it("shows another spelling as written, and a pick writes the operator's own name", () => {
    render(<Host only_when={{ key: "level", operator: "less_or_equal", value: 5 }} />);
    expect(operator().selectedOptions[0].textContent).toBe("less or equal (less_or_equal)");
    fireEvent.change(operator(), { target: { value: "gt" } });
    expect(onlyWhen()).toEqual({ key: "level", operator: "gt", value: 5 });
  });

  it("asks for no value under an operator that reads none", () => {
    render(<Host only_when={{ key: "level", operator: "gt", value: 5 }} />);
    fireEvent.change(operator(), { target: { value: "falsy" } });
    expect(onlyWhen()).toEqual({ key: "level", operator: "falsy" });
    expect(screen.queryByPlaceholderText("value")).toBeNull();
  });
});
