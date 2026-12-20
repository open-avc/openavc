import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// Each paging rule shows its number, by its place in the list, which is how
// the Stream Deck plugin names it when a device or variable it reads is
// deleted ("Page automation, Rule 2"). An entry that is not a rule keeps its
// place, as the plugin counts it.

import { AutoPageEditor } from "./AutoPageEditor";

describe("the paging rules", () => {
  it("are numbered by their place in the list", () => {
    const reads = { key: "var.mode", operator: "truthy" };
    render(
      <AutoPageEditor
        layout={{ type: "grid", max_pages: 3 }}
        config={{ auto_page: [{ page: 1, when: reads }, "not a rule", { page: 2, when: reads }] }}
        onConfigChange={() => {}}
      />,
    );
    expect(screen.getAllByText(/^Rule \d+$/).map((el) => el.textContent)).toEqual([
      "Rule 1", "Rule 2", "Rule 3",
    ]);
  });
});

describe("a paging rule's buttons", () => {
  const first = { page: 1, when: { key: "var.mode", operator: "truthy" } };
  const second = { page: 2, when: { key: "var.night", operator: "truthy" } };

  function renderRules() {
    const onConfigChange = vi.fn();
    render(
      <AutoPageEditor
        layout={{ type: "grid", max_pages: 3 }}
        config={{ auto_page: [first, second] }}
        onConfigChange={onConfigChange}
      />,
    );
    return onConfigChange;
  }

  it("move a rule down and up, the first having no Move up and the last no Move down", () => {
    const onConfigChange = renderRules();
    expect(screen.getAllByTitle("Move down")).toHaveLength(1);
    expect(screen.getAllByTitle("Move up")).toHaveLength(1);
    fireEvent.click(screen.getByTitle("Move down"));
    fireEvent.click(screen.getByTitle("Move up"));
    expect(onConfigChange.mock.calls.map(([c]) => c.auto_page)).toEqual([[second, first], [second, first]]);
  });

  it("add a rule after the others", () => {
    const onConfigChange = renderRules();
    fireEvent.click(screen.getByText("+ Add paging rule"));
    expect(onConfigChange.mock.calls[0][0].auto_page).toEqual([
      first, second, { page: 0, when: { key: "", operator: "truthy" } },
    ]);
  });

  it("remove the rule they belong to", () => {
    const onConfigChange = renderRules();
    fireEvent.click(screen.getAllByTitle("Remove rule")[0]);
    expect(onConfigChange.mock.calls[0][0].auto_page).toEqual([second]);
  });
});
