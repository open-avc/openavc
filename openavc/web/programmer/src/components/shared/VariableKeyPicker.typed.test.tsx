import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

/**
 * Typing "$" in a value box puts the key picker in the box's place. What is
 * typed next is the picker's search, so "$trigger.message" typed straight
 * through picks that field; closed with nothing picked, the box comes back
 * empty instead of holding a "$" that means nothing.
 */

vi.mock("../../store/projectStore", () => {
  const state = { project: { variables: [{ id: "source", type: "string", label: "Source" }], devices: [], macros: [], ui: { pages: [] } } };
  return { useProjectStore: Object.assign((selector: (s: unknown) => unknown) => selector(state), { getState: () => state }) };
});
vi.mock("../../store/connectionStore", () => {
  const state = { liveState: {}, connected: true };
  return { useConnectionStore: Object.assign((selector: (s: unknown) => unknown) => selector(state), { getState: () => state }) };
});

import { ParamInput } from "./ParamInput";

function Box({ told }: { told: (value: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <ParamInput
      def={{ type: "string" }}
      value={value}
      onChange={(next) => { setValue(next); told(next); }}
      allowDynamic
      showTriggerContext
      placeholder="Value"
    />
  );
}

const typeDollar = () => {
  const told = vi.fn();
  render(<Box told={told} />);
  fireEvent.change(screen.getByPlaceholderText("Value"), { target: { value: "$" } });
  return { told, search: () => screen.getByPlaceholderText("Search state keys...") };
};

describe("a value typed from its $", () => {
  it("goes on in the picker's search, and Enter picks the field typed in full", () => {
    const { told, search } = typeDollar();
    expect(document.activeElement).toBe(search());
    fireEvent.change(search(), { target: { value: "trigger.message" } });
    fireEvent.keyDown(search(), { key: "Enter" });
    expect(told).toHaveBeenLastCalledWith("$trigger.message");
    expect(screen.queryByPlaceholderText("Search state keys...")).toBeNull();
  });

  it("picks the only key left with Enter, and nothing while several are", () => {
    const { told, search } = typeDollar();
    fireEvent.change(search(), { target: { value: "trigger" } });
    fireEvent.keyDown(search(), { key: "Enter" });
    expect(told).toHaveBeenLastCalledWith("$");
    fireEvent.change(search(), { target: { value: "source" } });
    fireEvent.keyDown(search(), { key: "Enter" });
    expect(told).toHaveBeenLastCalledWith("$var.source");
  });

  it("gives the empty box back when nothing is picked", () => {
    const { told, search } = typeDollar();
    fireEvent.keyDown(search(), { key: "Escape" });
    expect(told).toHaveBeenLastCalledWith("");
    expect(screen.getByPlaceholderText("Value")).toBeTruthy();
  });
});
