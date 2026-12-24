import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

/**
 * A Set Variable step stores what is typed as the variable's own type. A
 * project's number variables are written integer and float as well as number
 * (the starter projects ship integer ones), and each stores a number.
 */

const mocks = vi.hoisted(() => ({
  projectState: {
    project: {
      devices: [],
      device_groups: [],
      variables: [
        { id: "volume", type: "integer", default: 50 },
        { id: "gain", type: "float", default: 0 },
        { id: "level", type: "number", default: 0 },
        { id: "room_number", type: "string", default: "" },
      ],
      ui: { pages: [] },
    },
  },
}));

vi.mock("../../api/restClient", () => ({
  getDevice: vi.fn(async () => ({})),
  listPlugins: vi.fn(async () => []),
}));

vi.mock("../../store/projectStore", () => {
  const state = mocks.projectState;
  return {
    useProjectStore: Object.assign(
      (selector: (s: unknown) => unknown) => selector(state),
      { getState: () => state },
    ),
  };
});

vi.mock("../../store/connectionStore", () => {
  const state = { liveState: {}, connected: true };
  return {
    useConnectionStore: Object.assign(
      (selector: (s: unknown) => unknown) => selector(state),
      { getState: () => state },
    ),
  };
});

import { StepEditor } from "./StepEditor";
import type { MacroStep } from "../../api/types";

function renderStep(step: MacroStep) {
  const onChange = vi.fn();
  render(<StepEditor step={step} macros={[]} currentMacroId="m1" onChange={onChange} />);
  return onChange;
}

function valueBox(type: string): HTMLInputElement {
  return screen.getByPlaceholderText(new RegExp(`^${type} \\(default`)) as HTMLInputElement;
}

describe("the value of a Set Variable step", () => {
  it.each([
    ["integer", "volume"],
    ["float", "gain"],
    ["number", "level"],
  ])("is stored as a number for a variable of type %s", (type, id) => {
    const onChange = renderStep({ action: "state.set", key: `var.${id}`, value: 10 });
    expect(valueBox(type).type).toBe("number");
    fireEvent.change(valueBox(type), { target: { value: "50" } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ value: 50 }));
  });

  it("is stored as text for a string variable", () => {
    const onChange = renderStep({ action: "state.set", key: "var.room_number", value: "" });
    expect(valueBox("string").type).toBe("text");
    fireEvent.change(valueBox("string"), { target: { value: "101" } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ value: "101" }));
  });
});
