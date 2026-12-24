import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

// What a query about one child may report: the variables its type declares,
// then the properties every child has, on a poll query, a response rule's
// follow-up and a start-up step alike.

import { LifecycleEditor } from "./LifecycleEditor";
import { QueryListEditor } from "./QueryListEditor";
import type { DriverDefinition } from "../../api/types";
import type { QueryEntry } from "./queryEntryHelpers";

const OF_A_ZONE = ["level", "online", "label", "offline_reason", "offline_detail"];

function draftWith(extra: Partial<DriverDefinition> = {}): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    state_variables: { power: { type: "boolean", label: "Power" } },
    child_entity_types: {
      zone: { label: "Zone", state_variables: { level: { type: "integer", label: "Level" } } },
    },
    ...extra,
  } as unknown as DriverDefinition;
}

function reports(): string[] {
  const box = screen.getByTitle(/^Which state variable the device's reply reports/);
  return [...box.querySelectorAll("option")].map((o) => o.value).filter(Boolean);
}

function queryList(query: QueryEntry, routedChildType?: string) {
  render(
    <QueryListEditor
      draft={draftWith()}
      queries={[query]}
      onChange={vi.fn()}
      routedChildType={routedChildType}
      addLabel="Add"
    />,
  );
}

describe("the Reports choices of a query about one child", () => {
  it("are the child's variables and the properties every child has, on a poll query", () => {
    queryList({ each_child: "zone", send: "ZO{child_id}?" });
    expect(reports()).toEqual(OF_A_ZONE);
  });

  it("are the same on a follow-up about the child its rule writes", () => {
    queryList("ZN{child_id}?", "zone");
    expect(reports()).toEqual(OF_A_ZONE);
  });

  it("are the same on a start-up step sent per child", () => {
    const draft = draftWith({ on_connect: [{ each_child: "zone", send: "ZO{child_id}?" }] });
    render(<LifecycleEditor draft={draft} onUpdate={vi.fn()} />);
    expect(reports()).toEqual(OF_A_ZONE);
  });

  it("stay the device's own variables on a query sent once", () => {
    queryList("PWR?");
    expect(reports()).toEqual(["power"]);
  });
});
