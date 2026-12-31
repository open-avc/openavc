import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ProjectConfig } from "../../api/types";
import { projectOf } from "../../test/collectionFixtures";

// What is over the canvas while a collection is being changed, and what is
// asked before it is closed.

const { edits } = vi.hoisted(() => ({ edits: { cancelEdit: vi.fn(), saveEdit: vi.fn() } }));
vi.mock("../../store/collectionEdits", async (orig) => ({ ...(await orig<object>()), ...edits }));

import { useCollectionsStore, type Closing } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { CloseEditDialog, EditBar } from "./EditBar";

type Parts = Record<string, Record<string, string>>;
const EDIT = { id: "a1", name: "Zone audio" };
const WITHOUT = [{ where: "Level", why: "It opens a page that is not in this collection." }];

function openWith(parts: Parts, editing: object | null = { id: "c1", page: "zone" }) {
  const added = [{ ...EDIT, parts: { page: { zone: "m" }, ...parts }, waiting: {}, editing }] as ProjectConfig["added_collections"];
  useProjectStore.setState({ project: projectOf({ home: [], zone: ["level"] }, { added_collections: added }) });
}

const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  for (const fn of Object.values(edits)) fn.mockReset();
  useCollectionsStore.setState({ closing: null });
});

describe("the bar over the canvas", () => {
  it("says which collection the page is, with Cancel and Save", () => {
    openWith({ control: { level: "m" } });
    render(<EditBar page="zone" />);
    expect(screen.getByRole("region", { name: "Editing a collection" })).toHaveTextContent("Editing the collection Zone audioCancelSave collection");
    press("Cancel");
    expect(edits.cancelEdit).toHaveBeenCalledExactlyOnceWith(expect.objectContaining(EDIT));
    press("Save collection");
    expect(edits.saveEdit).toHaveBeenCalledExactlyOnceWith(expect.objectContaining(EDIT));
  });

  it.each([
    [{ macro: { start: "m" } }, "Its macros are under Macros until you save or cancel."],
    [{ script: { start: "m" } }, "Its scripts are under Code until you save or cancel."],
    [{ macro: { start: "m" }, script: { go: "m" } }, "Its macros and scripts are under Macros and Code until you save or cancel."],
  ] as [Parts, string][])("says where the rest of it is", (parts, where) => {
    openWith(parts);
    render(<EditBar page="zone" />);
    expect(screen.getByRole("region")).toHaveTextContent(`${where} They do not start by themselves while you edit.`);
  });

  it("is not there on another page, or on one that was only added", () => {
    openWith({});
    const { container, rerender } = render(<EditBar page="home" />);
    expect(container).toBeEmptyDOMElement();
    openWith({}, null);
    rerender(<EditBar page="zone" />);
    expect(container).toBeEmptyDOMElement();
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
