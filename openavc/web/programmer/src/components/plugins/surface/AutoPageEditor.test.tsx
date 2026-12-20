import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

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
