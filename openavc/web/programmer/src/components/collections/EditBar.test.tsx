import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ProjectConfig } from "../../api/types";
import { projectOf } from "../../test/collectionFixtures";

// What is over the canvas while a collection is being changed.

const { edits } = vi.hoisted(() => ({ edits: { cancelEdit: vi.fn(), saveEdit: vi.fn(), showPartOf: vi.fn() } }));
vi.mock("../../store/collectionEdits", async (orig) => ({ ...(await orig<object>()), ...edits }));

import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { EditBar } from "./EditBar";

type Parts = Record<string, Record<string, string>>;
const ONLY_HERE = "This page is only here while you edit. It goes away when you save or cancel.";
const EDIT = { id: "a1", name: "Zone audio" };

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
  useCollectionsStore.setState({ closing: null, open: [] });
});

describe("the bar over the canvas", () => {
  it("says which collection the page is, with Cancel and Save", () => {
    openWith({ control: { level: "m" } });
    render(<EditBar kind="page" id="zone" />);
    expect(screen.getByRole("region", { name: "Editing a collection" })).toHaveTextContent(`Editing the collection Zone audio${ONLY_HERE}CancelSave collection`);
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
    expect(screen.getByRole("region")).toHaveTextContent(`Nothing in it starts by itself while you edit.Also in it:${rest.join("")}`);
    press(rest[0]);
    expect(edits.showPartOf).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ called: rest[0] }));
  });

  it("says what it works while it is edited, on the page and over a macro that was made for it since", () => {
    openWith({});
    useCollectionsStore.setState({ open: [{ id: "a1", uses: ["East Mixer", "Patio"], lacks: [], parts: { page: ["zone"], macro: ["own"] } }] });
    const page = render(<EditBar kind="page" id="zone" />);
    expect(screen.getByRole("region")).toHaveTextContent("This page is only here while you edit, connected to East Mixer, Patio. It goes away when you save or cancel.");
    page.unmount();
    render(<EditBar kind="macro" id="own" />);
    expect(screen.getByRole("region")).toHaveTextContent("Editing the collection Zone audioConnected to East Mixer, Patio while you edit. Nothing in it starts by itself while you edit.Also in it:zone");
  });

  it.each([
    [["House Mixer (Acme Mixer)"], "House Mixer (Acme Mixer) is not in this project.", "edit this in a project that has one."],
    [["House Mixer", "Wall"], "House Mixer and Wall are not in this project.", "edit this in a project that has them."],
  ])("says what cannot be changed in a project without %s", (lacks, first, last) => {
    openWith({});
    useCollectionsStore.setState({ open: [{ id: "a1", uses: [], lacks, parts: { page: ["zone"] } }] });
    render(<EditBar kind="page" id="zone" />);
    expect(screen.getByRole("region")).toHaveTextContent(`${first} You can move, rename and restyle everything here.`);
    expect(screen.getByRole("region")).toHaveTextContent(last);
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
    expect(useCollectionsStore.getState().closing).toMatchObject({ ...EDIT, look: null });
  });
});
