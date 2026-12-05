import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ProjectConfig } from "../../api/types";
import { useProjectStore } from "../../store/projectStore";

const macroReferences = vi.fn();
vi.mock("../../api/macroReferences", () => ({
  macroReferences: (...args: unknown[]) => macroReferences(...args),
}));

import { MacroDeleteDialog } from "./MacroDeleteDialog";

/** A reply the test answers when it chooses. */
function pending() {
  let answer: (refs: string[] | undefined) => void = () => {};
  const reply = new Promise<string[] | undefined>((resolve) => { answer = resolve; });
  macroReferences.mockReturnValueOnce(reply);
  return (refs: string[] | undefined) => act(async () => { answer(refs); await reply; });
}

const MACROS = [
  { id: "lights_on", name: "Lights On", steps: [] },
  { id: "start", name: "Start", steps: [{ action: "macro", macro: "lights_on" }] },
];
const UI = { pages: [{ id: "home", name: "Home", elements: [] }], master_elements: [] };

beforeEach(() => {
  macroReferences.mockReset();
  useProjectStore.setState({ project: { macros: MACROS, ui: UI } as unknown as ProjectConfig });
});

afterEach(() => {
  cleanup();
});

function show(macroId = "lights_on", handlers = { onConfirm: vi.fn(), onCancel: vi.fn() }) {
  const view = render(<MacroDeleteDialog macroId={macroId} macroName="Lights On" {...handlers} />);
  return { ...view, ...handlers };
}

describe("MacroDeleteDialog", () => {
  it("asks the platform about the macros and UI on screen, and lists what still uses the macro", async () => {
    const answer = pending();
    show();
    expect(macroReferences).toHaveBeenCalledWith("lights_on", { macros: MACROS, ui: UI });
    expect(screen.getByText('Delete macro "Lights On"?')).toBeTruthy();
    expect(screen.getByText("Checking what uses this macro...")).toBeTruthy();
    await answer(['Macro "Start": 1 step(s)', 'Script "evening.py"']);
    expect(screen.queryByText("Checking what uses this macro...")).toBeNull();
    expect(screen.getByText(/This macro is referenced in 2 place\(s\):/)).toBeTruthy();
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      'Macro "Start": 1 step(s)',
      'Script "evening.py"',
    ]);
  });

  it("says nothing more when nothing uses the macro", async () => {
    const answer = pending();
    show();
    await answer([]);
    expect(screen.queryByText(/referenced in/)).toBeNull();
    expect(screen.queryByText(/Checking|Could not check/)).toBeNull();
  });

  it("says it could not check when the platform did not answer, never that nothing uses it", async () => {
    const answer = pending();
    show();
    await answer(undefined);
    expect(screen.getByText("Could not check what uses this macro.")).toBeTruthy();
    expect(screen.queryByText(/referenced in/)).toBeNull();
  });

  it("deletes or cancels in every state", async () => {
    const answer = pending();
    const { onConfirm, onCancel } = show();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    await answer(undefined);
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onConfirm).toHaveBeenCalledTimes(2);
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it("never shows one macro's answer under another's question", async () => {
    const first = pending();
    const second = pending();
    const { rerender, onConfirm, onCancel } = show("lights_on");
    rerender(<MacroDeleteDialog macroId="start" macroName="Start" onConfirm={onConfirm} onCancel={onCancel} />);
    await first(['Macro "Start": 1 step(s)']);
    expect(screen.queryByText(/referenced in/)).toBeNull();
    expect(screen.getByText("Checking what uses this macro...")).toBeTruthy();
    await second([]);
    expect(screen.queryByText(/Checking|referenced in/)).toBeNull();
  });
});
