import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ButtonBindingEditor, type ButtonBindings } from "./ButtonBindingEditor";
import type { ProjectConfig } from "../../api/types";

// A control surface (the Stream Deck plugin) runs a key's press by its first
// action object, skipping an entry that is not one; a touch panel reads the
// list's first entry. The editor shows and edits the action each runtime
// runs, and writes the entries before it back as they were.

const project = { devices: [], macros: [], ui: { pages: [] } } as unknown as ProjectConfig;

const toggle = {
  action: "state.set", key: "var.mute", value: true,
  mode: "toggle", toggle_key: "var.mute", toggle_value: true, on_label: "Muted", off_label: "Live",
};

function editKey(bindings: ButtonBindings, skipNonActions: boolean) {
  const onBindingsChange = vi.fn();
  render(
    <ButtonBindingEditor
      bindings={bindings}
      project={project}
      onBindingsChange={onBindingsChange}
      showToggleLabels
      skipNonActions={skipNonActions}
    />,
  );
  return onBindingsChange;
}

function shownMode(): string {
  return (screen.getByDisplayValue(/fires|on\/off|Long Press/) as HTMLSelectElement).value;
}

describe("a deck key whose press list starts with an entry that is not an action", () => {
  const stored = { press: ["x", toggle] } as unknown as ButtonBindings;

  it("shows the toggle the deck runs", () => {
    editKey(stored, true);
    expect(shownMode()).toBe("toggle");
    expect(screen.getByDisplayValue("Muted")).toBeTruthy();
  });

  it("edits that toggle in place and keeps the entry before it", () => {
    const changed = editKey(stored, true);
    fireEvent.change(screen.getByDisplayValue("Muted"), { target: { value: "Mic off" } });
    expect(changed).toHaveBeenCalledWith({ press: ["x", { ...toggle, on_label: "Mic off" }] });
  });

  it("changes its mode on that action, never on a second one", () => {
    const changed = editKey(stored, true);
    fireEvent.change(screen.getByDisplayValue(/on\/off/), { target: { value: "hold_repeat" } });
    const { press } = changed.mock.calls[0][0] as { press: unknown[] };
    expect(press).toHaveLength(2);
    expect(press[0]).toBe("x");
    expect(press[1]).toMatchObject({ action: "state.set", mode: "hold_repeat" });
  });
});

describe("a touch panel button whose press list starts with an entry that is not an action", () => {
  it("shows the tap the panel runs, and writes its first action in that entry's place", () => {
    const changed = editKey({ press: ["x", toggle] } as unknown as ButtonBindings, false);
    expect(shownMode()).toBe("tap");
    fireEvent.change(screen.getByDisplayValue(/fires once/), { target: { value: "hold_repeat" } });
    expect(changed).toHaveBeenCalledWith({ press: [{ mode: "hold_repeat" }] });
  });
});

describe("a press written as one action, not a list", () => {
  it("is read as that action, as both runtimes read it", () => {
    for (const skip of [true, false]) {
      const changed = editKey({ press: toggle } as unknown as ButtonBindings, skip);
      expect(shownMode()).toBe("toggle");
      fireEvent.change(screen.getByDisplayValue("Live"), { target: { value: "Open" } });
      expect(changed).toHaveBeenCalledWith({ press: [{ ...toggle, off_label: "Open" }] });
      document.body.innerHTML = "";
    }
  });
});
