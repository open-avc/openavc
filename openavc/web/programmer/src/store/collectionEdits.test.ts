import { describe, it, expect, vi, beforeEach } from "vitest";
import type { ProjectConfig } from "../api/types";
import { projectOf, refused, summary } from "../test/collectionFixtures";

// Opening a collection to change it, saving it and closing it: what is on
// screen, what is asked first, and what can be undone after. The stores are
// the real ones and the server is one that holds a project.

const { api, getProject, saveProject } = vi.hoisted(() => ({
  api: {
    openCollection: vi.fn(), keepChangedCollection: vi.fn(), takeOutAddedCollection: vi.fn(), planTakeOut: vi.fn(), listCollections: vi.fn(),
  },
  getProject: vi.fn(),
  saveProject: vi.fn(),
}));
vi.mock("../api/collectionsClient", async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock("../api/restClient", () => ({ getProject, saveProject, ConflictError: class ConflictError extends Error {} }));

import { cancelEdit, closedWithPage, editCollection, saveEdit, saveEditAsMine } from "./collectionEdits";
import { editOf, editWith, openEdits, partsOf } from "./openEdits";
import { useCollectionsStore } from "./collectionsStore";
import { useNavigationStore } from "./navigationStore";
import { useProjectStore } from "./projectStore";
import { useToastStore } from "./toastStore";
import { useUIBuilderStore } from "./uiBuilderStore";

const EDIT = { id: "a1", name: "Zone audio" };
const HOME = { home: ["hello"] };
const record = { ...EDIT, parts: { page: { zone_audio: "m" }, control: { level: "m" } }, waiting: {}, editing: { id: "c1", page: "zone_audio", names: { control: { level: "level" } } } };
const OPEN = projectOf({ ...HOME, zone_audio: ["level"] }, { added_collections: [record] });
const CLOSED = projectOf(HOME);
const ANSWER = { goes: [], stays: [] as { name: string; why: string }[], changed: 0, not_running: [] };
const LOOK = { news: [{ where: "Lamp", why: "Adding it asks for both." }], left_out: [{ where: "Level", why: "It is a plugin's." }], offers: [], stays: [], changed_since: false };
const NOTHING_SEEN = { seen: [], also: [], clash: "" };
const asked = (look: object) => refused(409, { code: "look_first", detail: "x", ...look });

const builder = () => useUIBuilderStore.getState();
const collections = () => useCollectionsStore.getState();
const said = () => useToastStore.getState().toasts.map((t) => t.message);
const pagesNow = () => useProjectStore.getState().project!.ui.pages;
const changeTo = (pages: Record<string, string[]>) => useProjectStore.getState().update({ ui: { ...OPEN.ui, ...projectOf(pages).ui } });
const undoes = () => builder().undoStack.map((entry) => entry.description);

/** The project the server has, which each change leaves as `to`. */
let held: { project: ProjectConfig; revision: number };
const becomes = <T extends object>(to: ProjectConfig, answer: T) => async () => {
  held = { project: to, revision: held.revision + 1 };
  return { ...answer, revision: `r${held.revision}` };
};

function startsWith(project: ProjectConfig) {
  held = { project, revision: 1 };
  useProjectStore.setState({
    project, etag: '"r1"', revision: "r1", dirty: false, saving: false, savePending: false, saveRetryIn: null,
    error: null, conflictDetected: false, undoStack: [], redoStack: [],
  } as never);
}

beforeEach(() => {
  for (const fn of [...Object.values(api), getProject, saveProject]) fn.mockReset();
  startsWith(CLOSED);
  saveProject.mockImplementation(async (project: ProjectConfig) => {
    held = { project, revision: held.revision + 1 };
    return { etag: `"r${held.revision}"` };
  });
  getProject.mockImplementation(async () => ({ ...held.project, _etag: `"r${held.revision}"` }));
  api.openCollection.mockImplementation(becomes(OPEN, { id: "a1", page: "zone_audio", not_running: [] }));
  api.keepChangedCollection.mockImplementation(becomes(CLOSED, ANSWER));
  api.takeOutAddedCollection.mockImplementation(becomes(CLOSED, ANSWER));
  api.planTakeOut.mockResolvedValue(ANSWER);
  api.listCollections.mockResolvedValue({ collections: [summary({ version: "v2" })], unusable: [], drivers: [] });
  useUIBuilderStore.setState({ undoStack: [], redoStack: [], stepping: false, selectedPageId: "home", selectedElementIds: [], previewMode: false });
  useCollectionsStore.setState({ open: [], adding: null, busy: null, closing: null, collections: [summary()], unusable: [] });
  useToastStore.setState({ toasts: [] });
});

describe("opening one", () => {
  it("goes to the page it is on, in the version that is listed", async () => {
    await editCollection(summary());
    expect(api.openCollection).toHaveBeenCalledExactlyOnceWith("c1", { id: expect.any(String), version: "v1" }, '"r1"');
    expect(builder().selectedPageId).toBe("zone_audio");
    const open = openEdits(useProjectStore.getState().project, []);
    expect(editWith(open, "page", "zone_audio")).toMatchObject(EDIT);
    expect(editWith(open, "page", "home")).toBeUndefined();
  });

  it("goes to the one that is open already", async () => {
    startsWith(OPEN);
    await editCollection(summary());
    expect(api.openCollection).not.toHaveBeenCalled();
    expect(builder().selectedPageId).toBe("zone_audio");
  });

  it.each([
    [{ macro: { start: "m" } }, "macros", { type: "macro", id: "start" }],
    [{ script: { notes: "m" } }, "scripts", { type: "script", id: "notes" }],
  ])("goes to the first there is to change when it has nothing on a page, and back once closed", async (parts, view, pendingFocus) => {
    const only = { ...record, parts: { page: { zone_audio: "m" }, ...parts } };
    const over = { added_collections: [only], macros: [{ id: "start", name: "Start", steps: [] }], scripts: [{ id: "notes", file: "notes.py" }] };
    api.openCollection.mockImplementation(becomes(projectOf({ ...HOME, zone_audio: [] }, over as never), { id: "a1", page: "zone_audio", not_running: [] }));
    await editCollection(summary());
    expect(useNavigationStore.getState()).toMatchObject({ activeView: view, pendingFocus });
    await cancelEdit(EDIT);
    expect(useNavigationStore.getState().activeView).toBe("ui-builder");
  });

  it("asks to close it when its page was deleted, and never opens it over what is left", async () => {
    startsWith({ ...CLOSED, added_collections: [record] });
    api.planTakeOut.mockResolvedValue({ ...ANSWER, changed: 1 });
    await editCollection(summary());
    await vi.waitFor(() => expect(collections().closing).toMatchObject({ ...EDIT, look: null }));
    expect(api.openCollection).not.toHaveBeenCalled();
    expect(said()).toEqual([]);
  });

  it("closes it and says so when its page was deleted with nothing else changed", async () => {
    startsWith({ ...CLOSED, added_collections: [record] });
    await editCollection(summary());
    await vi.waitFor(() => expect(said()).toEqual(["Zone audio was closed, because its page was deleted. The collection did not change."]));
    expect(api.takeOutAddedCollection).toHaveBeenCalledOnce();
  });

  it("goes to the page that is left of one that is whole pages", async () => {
    const pages = { ...record, parts: { page: { zone_audio: "m", more: "m" } }, editing: { ...record.editing, names: { page: { zone_audio: "a", more: "b" }, control: { on: "on" } } } };
    startsWith(projectOf({ ...HOME, more: ["on"] }, { added_collections: [pages] }));
    await editCollection(summary());
    expect(builder().selectedPageId).toBe("more");
  });

  it("has what was made for it since, as the server says", () => {
    const over = { added_collections: [record], macros: [{ id: "extra", name: "Extra", steps: [] }] };
    const held = projectOf({ ...HOME, zone_audio: ["level"] }, over as never);
    const [edit] = openEdits(held, [{ id: "a1", uses: [], lacks: [], parts: { page: ["zone_audio"], macro: ["extra"] } }]);
    expect(editWith([edit], "macro", "extra")).toBe(edit);
    expect(partsOf(edit, held).map(({ called }) => called)).toEqual([held.ui.pages[1].name, "Extra"]);
  });

  it("shows the scripts of one that came in a file first, and opens it once they are read", async () => {
    const unread = summary({ unread: true });
    await editCollection(unread);
    expect(api.openCollection).not.toHaveBeenCalled();
    expect(collections().adding).toMatchObject({ collection: unread, editing: true, questions: null });
    await editCollection(unread, true);
    expect(collections().adding).toBeNull();
    expect(builder().selectedPageId).toBe("zone_audio");
  });

  it("says why it did not, and lists what is there now", async () => {
    api.openCollection.mockReset().mockRejectedValue(refused(409, { code: "changed", detail: "This collection has been changed since. Try again." }));
    await editCollection(summary());
    expect(said()).toEqual(["This collection has been changed since. Try again."]);
    expect(builder().selectedPageId).toBe("home");
    await vi.waitFor(() => expect(collections().collections[0].version).toBe("v2"));
  });

  it("opens one for two presses", async () => {
    await Promise.all([editCollection(summary()), editCollection(summary())]);
    expect(api.openCollection).toHaveBeenCalledOnce();
  });
});

describe("closing one", () => {
  const move = () => builder().pushUndo({ pages: projectOf({ home: ["hello", "before"] }).ui.pages }, "Move");

  it.each([["saved", saveEdit], ["cancelled", cancelEdit]])("goes back to the page and the undo history from before, once %s", async (_how, close) => {
    move();
    await editCollection(summary());
    expect(undoes()).toEqual([]);
    builder().pushUndo({ pages: OPEN.ui.pages }, "Label");
    await close(EDIT);
    expect(builder().selectedPageId).toBe("home");
    expect(undoes()).toEqual(["Move"]);
  });

  it.each([["saved", saveEdit], ["cancelled", cancelEdit]])("can undo what was changed on another page meanwhile, once %s", async (_how, close) => {
    move();
    await editCollection(summary());
    builder().pushUndo({ pages: pagesNow() }, "Label");
    changeTo({ home: ["hello"], zone_audio: ["level", "mute"] });
    builder().pushUndo({ pages: pagesNow() }, "Delete");
    changeTo({ home: [], zone_audio: ["level", "mute"] });
    const without = projectOf({ home: [] });
    api.keepChangedCollection.mockImplementation(becomes(without, ANSWER));
    api.takeOutAddedCollection.mockImplementation(becomes(without, ANSWER));
    await close(EDIT);
    expect(undoes()).toEqual(["Move", "Delete"]);
    builder().undo();
    expect(pagesNow()).toEqual(CLOSED.ui.pages);
  });

  it("keeps what came before it to itself until every one that is open is closed", async () => {
    move();
    await editCollection(summary());
    builder().pushUndo({ pages: pagesNow() }, "Delete");
    changeTo({ home: [], zone_audio: ["level"] });
    const other = { ...record, id: "a2", parts: { page: { second: "m" } }, editing: { id: "c2", page: "second" } };
    const both = { ...projectOf({ home: [], zone_audio: ["level"], second: ["level"] }), added_collections: [record, other] } as ProjectConfig;
    api.openCollection.mockImplementation(becomes(both, { id: "a2", page: "second", not_running: [] }));
    await editCollection(summary({ id: "c2" }));
    expect(undoes()).toEqual([]);
    api.takeOutAddedCollection.mockImplementation(becomes({ ...projectOf({ home: [], second: ["level"] }), added_collections: [other] } as ProjectConfig, ANSWER));
    await cancelEdit(EDIT);
    expect(undoes()).toEqual([]);
    api.takeOutAddedCollection.mockImplementation(becomes(projectOf({ home: [] }), ANSWER));
    await cancelEdit({ id: "a2", name: "Second" });
    expect(undoes()).toEqual(["Move", "Delete"]);
  });

  it("drops the undo history when somebody else changed something meanwhile, and says so", async () => {
    move();
    await editCollection(summary());
    api.keepChangedCollection.mockImplementation(async () => {
      held = { project: projectOf({ home: ["hello", "new"] }), revision: held.revision + 2 };
      return { ...ANSWER, revision: `r${held.revision - 1}` };
    });
    await saveEdit(EDIT);
    expect(undoes()).toEqual([]);
    expect(said()).toContainEqual(expect.stringContaining("Undo history was cleared"));
  });

  it("says that it is saved and that projects with it are not changed, and lists it as it is now", async () => {
    startsWith(OPEN);
    await saveEdit(EDIT);
    expect(api.keepChangedCollection).toHaveBeenCalledExactlyOnceWith("a1", NOTHING_SEEN, '"r1"');
    expect(said()).toEqual(["Zone audio was saved. Projects that already have it did not change."]);
    await vi.waitFor(() => expect(collections().collections[0].version).toBe("v2"));
  });

  it("says what the new one is called when it was saved as one", async () => {
    startsWith(OPEN);
    api.keepChangedCollection.mockImplementation(becomes(CLOSED, { ...ANSWER, collection: summary({ id: "c9", name: "Zone audio 4" }) }));
    await saveEdit(EDIT);
    expect(said()).toEqual(["Saved as a new collection, Zone audio 4."]);
  });

  it("shows what there is to know first, and then saves it", async () => {
    startsWith(OPEN);
    api.keepChangedCollection.mockRejectedValueOnce(asked(LOOK));
    await saveEdit(EDIT);
    expect(collections().closing).toEqual({ ...EDIT, look: LOOK, also: [], stays: [] });
    expect(said()).toEqual([]);
    await saveEdit(EDIT, { look: LOOK, also: [], clash: "" });
    expect(api.keepChangedCollection).toHaveBeenLastCalledWith("a1", { seen: [["Lamp", "Adding it asks for both."], ["Level", "It is a plugin's."]], also: [], clash: "" }, '"r1"');
    expect(collections().closing).toBeNull();
  });

  it("asks again when an offer that was taken brings something new, with that offer still ticked", async () => {
    startsWith(OPEN);
    const offer = { kind: "macro", id: "extra", name: "Extra", why: "It was made while this was open." };
    api.keepChangedCollection.mockRejectedValueOnce(asked(LOOK));
    await saveEdit(EDIT, { look: { ...LOOK, news: [], left_out: [], offers: [offer] }, also: [["macro", "extra"]], clash: "" });
    expect(api.keepChangedCollection).toHaveBeenLastCalledWith("a1", { seen: [["macro", "extra"]], also: [["macro", "extra"]], clash: "" }, '"r1"');
    expect(collections().closing).toEqual({ ...EDIT, look: { ...LOOK, offers: [offer] }, also: [["macro", "extra"]], stays: [] });
  });

  it("stays open when it cannot be saved, with the reason that was given", async () => {
    startsWith(OPEN);
    api.keepChangedCollection.mockRejectedValue(refused(422, { code: "nothing_to_save", detail: "It holds more than 512 controls." }));
    await saveEdit(EDIT);
    expect(said()).toEqual(["It holds more than 512 controls."]);
    expect(editOf(useProjectStore.getState().project, "c1")).toBeDefined();
  });

  it("asks before changes are dropped, and then drops them", async () => {
    startsWith(OPEN);
    api.planTakeOut.mockResolvedValue({ ...ANSWER, changed: 2 });
    await cancelEdit(EDIT);
    expect(collections().closing).toEqual({ ...EDIT, look: null, also: [], stays: [] });
    expect(api.takeOutAddedCollection).not.toHaveBeenCalled();
    await cancelEdit(EDIT, true);
    expect(api.takeOutAddedCollection).toHaveBeenCalledExactlyOnceWith("a1", true, '"r1"');
    expect(collections().closing).toBeNull();
  });

  it("asks when some of it would stay in the project, with nothing changed", async () => {
    startsWith(OPEN);
    const stays = [{ name: "Zone audio", why: "Go uses it." }];
    api.planTakeOut.mockResolvedValue({ ...ANSWER, stays });
    await cancelEdit(EDIT);
    expect(collections().closing).toMatchObject({ ...EDIT, look: null, stays });
    expect(api.takeOutAddedCollection).not.toHaveBeenCalled();
  });

  it("closes when the page it is on is deleted, and not with any other page", async () => {
    startsWith(OPEN);
    expect(closedWithPage("home")).toBe(false);
    expect(closedWithPage("zone_audio")).toBe(true);
    await vi.waitFor(() => expect(api.takeOutAddedCollection).toHaveBeenCalledExactlyOnceWith("a1", true, '"r1"'));
  });

  it("asks nothing when nothing was changed, however often Cancel is pressed", async () => {
    startsWith(OPEN);
    await Promise.all([cancelEdit(EDIT), cancelEdit(EDIT)]);
    expect(api.takeOutAddedCollection).toHaveBeenCalledOnce();
    expect(said()).toEqual([]);
  });

  it("stays open when it could not be closed, and says why", async () => {
    startsWith(OPEN);
    api.takeOutAddedCollection.mockRejectedValue(refused(507, { detail: "The disk is full." }));
    await cancelEdit(EDIT);
    expect(said()).toEqual(["The disk is full."]);
    expect(editOf(useProjectStore.getState().project, "c1")).toBeDefined();
  });
});

describe("saving one that is in a driver", () => {
  it("says what it does that the driver does not, and is saved as one of your own once that is chosen", async () => {
    startsWith(OPEN);
    const places = [{ name: "Mute", note: "It uses Screen." }];
    api.keepChangedCollection.mockRejectedValueOnce(refused(422, { code: "not_for_driver", detail: "It cannot be in Acme Mixer.", others: places }));
    await saveEdit(EDIT);
    expect(collections().closing).toMatchObject({ ...EDIT, look: null, refused: { why: "It cannot be in Acme Mixer.", places } });
    expect(said()).toEqual([]);

    // What there is to know is of saving it there, so that it stays chosen.
    api.keepChangedCollection.mockRejectedValueOnce(asked(LOOK));
    await saveEditAsMine(EDIT);
    expect(collections().closing).toMatchObject({ asMine: true });
    api.keepChangedCollection.mockImplementation(becomes(CLOSED, { ...ANSWER, collection: summary({ id: "new" }) }));
    await saveEdit(EDIT, { look: collections().closing!.look!, also: [], clash: "", as_mine: true });
    expect(api.keepChangedCollection.mock.lastCall?.[1]).toMatchObject({ as_mine: true });
    expect(said()).toEqual(["Saved as a new collection, Zone audio."]);
  });
});
