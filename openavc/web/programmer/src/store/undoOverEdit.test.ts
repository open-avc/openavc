import { describe, it, expect } from "vitest";
import type { ProjectConfig } from "../api/types";
import { projectOf } from "../test/collectionFixtures";
import type { ServerStep, UndoEntry } from "./uiBuilderStore.helpers";
import { afterClosing } from "./undoOverEdit";

// The undo history over a collection that was open and is closed.

const CLOSED = projectOf({ home: [] });
const OPEN = projectOf({ home: [], editing: ["level"] });
const pagesOf = (pages: Record<string, string[]>) => projectOf(pages).ui.pages;
const entry = (description: string, snapshot: UndoEntry["snapshot"]): UndoEntry => ({ description, snapshot });
const step = (description: string, of: string): UndoEntry => ({ description, snapshot: {}, step: { of } as ServerStep });
const after = (history: UndoEntry[], open: ProjectConfig = OPEN, closed: ProjectConfig = CLOSED) => afterClosing(history, open, closed);

describe("the undo history once a collection is closed", () => {
  it("has nothing of what was changed in the collection alone", () => {
    expect(after([entry("Label", { pages: pagesOf({ home: [], editing: [] }) })])).toEqual([null]);
  });

  it("has what was changed elsewhere, without the page the collection was on", () => {
    const [kept, dropped] = after([
      entry("Delete", { pages: pagesOf({ home: ["hello"], editing: ["level"] }) }),
      entry("Label", { pages: pagesOf({ home: [], editing: [] }) }),
    ]);
    expect(kept).toEqual(entry("Delete", { pages: pagesOf({ home: ["hello"] }) }));
    expect(dropped).toBeNull();
  });

  it("leaves the macros and variables that came with it out of what is put back", () => {
    const macro = (id: string) => ({ id, name: id, steps: [] });
    const open = projectOf({ home: [] }, { macros: [macro("own"), macro("its")] as never });
    const closed = projectOf({ home: [] }, { macros: [macro("own")] as never });
    const [kept] = after([entry("Delete a macro", { macros: [macro("own"), macro("gone"), macro("its")] as never })], open, closed);
    expect(kept?.snapshot.macros?.map(({ id }) => id)).toEqual(["own", "gone"]);
  });

  it("does not put back a script of the collection on a call of the project's own", () => {
    const call = (script?: string) => ({ home: [{ id: "go", bindings: { press: [{ action: "script.call", function: "go", ...(script && { script }) }] } }] });
    const withCall = (script?: string, label = "Go") => {
      const project = projectOf({ home: ["go"] }, { scripts: script ? [{ id: "its", file: "its.py" }] as never : [] });
      project.ui.pages[0].elements = call(script).home.map((one) => ({ ...one, label })) as never;
      return project;
    };
    const [kept] = after([entry("Label", { pages: withCall("its", "Before").ui.pages })], withCall("its"), withCall());
    expect(kept?.snapshot.pages).toEqual(withCall(undefined, "Before").ui.pages);
  });

  it("keeps a change the server made, but for one to what went with the collection", () => {
    const added = (...ids: string[]) => ids.map((id) => ({ id, name: id, parts: {}, waiting: {} }));
    const open = projectOf({ home: [] }, { added_collections: added("stays", "went") as never });
    const closed = projectOf({ home: [] }, { added_collections: added("stays") as never });
    expect(after([step("Add one", "stays"), step("Add another", "went")], open, closed).map((one) => one?.description)).toEqual(["Add one", undefined]);
  });

  it("keeps what was changed before a change the server made, whose own part is not known", () => {
    const history = [entry("Move", { pages: pagesOf({ home: ["hello"] }) }), step("Add one", "stays")];
    expect(after(history)).toEqual(history);
  });
});
