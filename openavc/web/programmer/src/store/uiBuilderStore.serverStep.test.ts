import { describe, it, expect, vi, beforeEach } from "vitest";
import type { ProjectConfig } from "../api/types";
import type { StepOutcome } from "./uiBuilderStore";

// An entry of the Builder's history only the server can take back or make
// again (a collection added), among the entries this tab takes back itself.

vi.mock("../api/restClient", () => ({ saveProject: vi.fn(), getProject: vi.fn(), ConflictError: class ConflictError extends Error {} }));

import { useProjectStore } from "./projectStore";
import { useUIBuilderStore } from "./uiBuilderStore";

const builder = () => useUIBuilderStore.getState();
const words = () => [builder().undoStack.map((e) => e.description), builder().redoStack.map((e) => e.description)];
const page = (name: string) => ({ id: "home", name, elements: [], layouts: [] });
const project = (name: string) => ({ macros: [], ui: { pages: [page(name)] } }) as unknown as ProjectConfig;

/** A step whose answer the test gives when it chooses. */
function step() {
  const answers: ((outcome: StepOutcome) => void)[] = [];
  const ask = () => new Promise<StepOutcome>((resolve) => { answers.push(resolve); });
  const one = { back: vi.fn(ask), again: vi.fn(ask) };
  const answer = async (outcome: StepOutcome) => {
    answers.pop()!(outcome);
    await vi.waitFor(() => expect(builder().stepping).toBe(false));
    await Promise.resolve();
  };
  return { ...one, answer };
}

beforeEach(() => {
  useProjectStore.setState({ project: project("Now"), dirty: false } as never);
  useUIBuilderStore.setState({ undoStack: [], redoStack: [], stepping: false, editRun: null });
});

describe("a change the server made, in the history", () => {
  it("moves from undo to redo and back once the server has done it", async () => {
    const one = step();
    builder().pushStep(one, "Add Zone audio");
    builder().undo();
    expect(words()).toEqual([["Add Zone audio"], []]);
    await one.answer("done");
    expect(words()).toEqual([[], ["Add Zone audio"]]);
    builder().redo();
    await one.answer("done");
    expect(words()).toEqual([["Add Zone audio"], []]);
    expect([one.back, one.again].map((fn) => fn.mock.calls.length)).toEqual([1, 1]);
  });

  it("takes one at a time: undo and redo wait for the server", async () => {
    const one = step();
    builder().pushUndo({ pages: project("Before").ui.pages }, "Rename");
    builder().pushStep(one, "Add Zone audio");
    builder().undo();
    builder().undo();
    builder().redo();
    expect(one.back).toHaveBeenCalledOnce();
    await one.answer("done");
    builder().undo();
    expect(words()).toEqual([[], ["Add Zone audio", "Rename"]]);
    expect(useProjectStore.getState().project!.ui.pages[0].name).toBe("Before");
  });

  it("stays where it was when the server could not", async () => {
    const one = step();
    builder().pushStep(one, "Add Zone audio");
    builder().undo();
    await one.answer("failed");
    expect(words()).toEqual([["Add Zone audio"], []]);
  });

  it("drops the history when part of it stayed, since no other entry fits the project", async () => {
    const one = step();
    builder().pushUndo({ pages: [] }, "Rename");
    builder().pushStep(one, "Add Zone audio");
    builder().undo();
    await one.answer("part");
    expect(words()).toEqual([[], []]);
  });

  it("does not come back when the history was dropped while the server worked", async () => {
    const one = step();
    builder().pushStep(one, "Add Zone audio");
    builder().undo();
    builder().clearUndoHistory();
    await one.answer("done");
    expect(words()).toEqual([[], []]);
  });

  it("a new edit takes away what could be made again", () => {
    useUIBuilderStore.setState({ redoStack: [{ description: "Rename", snapshot: {} }] });
    builder().pushStep(step(), "Add Zone audio");
    expect(words()).toEqual([["Add Zone audio"], []]);
  });
});
