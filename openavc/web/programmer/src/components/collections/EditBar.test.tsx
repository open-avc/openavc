import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ProjectConfig } from "../../api/types";
import { projectOf } from "../../test/collectionFixtures";

// What is over the canvas while a collection is being changed, and what is
// asked before it is closed.

const { edits } = vi.hoisted(() => ({ edits: { cancelEdit: vi.fn(), saveEdit: vi.fn(), showPartOf: vi.fn() } }));
vi.mock("../../store/collectionEdits", async (orig) => ({ ...(await orig<object>()), ...edits }));

import { useCollectionsStore, type Closing } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { CloseEditDialog, EditBar } from "./EditBar";

type Parts = Record<string, Record<string, string>>;
const EDIT = { id: "a1", name: "Zone audio" };
const WITHOUT = [{ where: "Level", why: "It opens a page that is not in this collection." }];

function openWith(parts: Parts, editing: object | null = { id: "c1", page: "zone" }) {
  const added = [{ ...EDIT, parts: { page: { zone: "m" }, ...parts }, waiting: {}, editing }] as ProjectConfig["added_collections"];
  const project = projectOf({ home: [], zone: ["level"] }, { added_collections: added });
  project.macros = [{ id: "start", name: "Start show", steps: [] }, { id: "own", name: "Own", steps: [] }];
  project.scripts = [{ id: "notes", file: "notes.py" }] as ProjectConfig["scripts"];
  useProjectStore.setState({ project });
}

const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  for (const fn of Object.values(edits)) fn.mockReset();
  useCollectionsStore.setState({ closing: null });
});

describe("the bar over the canvas", () => {
  it("says which collection the page is, with Cancel and Save", () => {
    openWith({ control: { level: "m" } });
    render(<EditBar kind="page" id="zone" />);
    expect(screen.getByRole("region", { name: "Editing a collection" })).toHaveTextContent("Editing the collection Zone audioCancelSave collection");
    press("Cancel");
    expect(edits.cancelEdit).toHaveBeenCalledExactlyOnceWith(expect.objectContaining(EDIT));
    press("Save collection");
    expect(edits.saveEdit).toHaveBeenCalledExactlyOnceWith(expect.objectContaining(EDIT));
  });

  it.each([
    ["page", "zone", ["Start show", "notes.py"]],
    ["macro", "start", ["zone", "notes.py"]],
    ["script", "notes", ["zone", "Start show"]],
  ] as const)("leads from the %s to the rest of it, and says that nothing runs by itself", (kind, id, rest) => {
    openWith({ macro: { start: "m" }, script: { notes: "m" } });
    render(<EditBar kind={kind} id={id} />);
    expect(screen.getByRole("region")).toHaveTextContent(`Also in it:${rest.join("")}Nothing in it starts by itself while you edit.`);
    press(rest[0]);
    expect(edits.showPartOf).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ called: rest[0] }));
  });

  it("is not there on another page or macro, or on a page that was only added", () => {
    openWith({ macro: { start: "m" } });
    const { container, rerender } = render(<><EditBar kind="page" id="home" /><EditBar kind="macro" id="own" /><EditBar kind="script" id={null} /></>);
    expect(container).toBeEmptyDOMElement();
    openWith({}, null);
    rerender(<EditBar kind="page" id="zone" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("saves nothing while the script on screen is not saved, and asks before that is dropped", () => {
    openWith({ script: { notes: "m" } });
    render(<EditBar kind="script" id="notes" unsaved />);
    expect(screen.getByRole("button", { name: "Save collection" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save collection" })).toHaveAttribute("title", "Save the script first");
    press("Cancel");
    expect(edits.cancelEdit).not.toHaveBeenCalled();
    expect(useCollectionsStore.getState().closing).toEqual({ ...EDIT, without: null });
  });
});

describe("what is asked before one is closed", () => {
  const ask = (closing: Closing) => { useCollectionsStore.setState({ closing }); render(<CloseEditDialog />); };

  it("drops its changes only once that is chosen", () => {
    ask({ ...EDIT, without: null });
    expect(screen.getByText("Drop your changes to Zone audio?")).toBeInTheDocument();
    press("Drop changes");
    expect(edits.cancelEdit).toHaveBeenCalledExactlyOnceWith({ ...EDIT, without: null }, true);
  });

  it("says what it would be saved without", () => {
    ask({ ...EDIT, without: WITHOUT });
    expect(screen.getByRole("listitem")).toHaveTextContent("Level: It opens a page that is not in this collection.");
    press("Save without them");
    expect(edits.saveEdit).toHaveBeenCalledExactlyOnceWith({ ...EDIT, without: WITHOUT }, true);
  });

  it.each([[null], [WITHOUT]])("goes on editing", (without) => {
    ask({ ...EDIT, without });
    press("Keep editing");
    expect(useCollectionsStore.getState().closing).toBeNull();
    expect(edits.cancelEdit).not.toHaveBeenCalled();
    expect(edits.saveEdit).not.toHaveBeenCalled();
  });
});
