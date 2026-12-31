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

import { cancelEdit, editCollection, editOf, editWith, saveEdit } from "./collectionEdits";
import { useCollectionsStore } from "./collectionsStore";
import { useNavigationStore } from "./navigationStore";
import { useProjectStore } from "./projectStore";
import { useToastStore } from "./toastStore";
import { useUIBuilderStore } from "./uiBuilderStore";

const EDIT = { id: "a1", name: "Zone audio" };
const HOME = { home: ["hello"] };
const record = { ...EDIT, parts: { page: { zone_audio: "m" }, control: { level: "m" } }, waiting: {}, editing: { id: "c1", page: "zone_audio" } };
const OPEN = projectOf({ ...HOME, zone_audio: ["level"] }, { added_collections: [record] });
const CLOSED = projectOf(HOME);
const ANSWER = { goes: [], stays: [] as { name: string; why: string }[], changed: 0, not_running: [] };
const LEFT_OUT = [{ where: "Level", why: "It opens a page that is not in this collection." }];

const builder = () => useUIBuilderStore.getState();
const collections = () => useCollectionsStore.getState();
const said = () => useToastStore.getState().toasts.map((t) => t.message);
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
  getProject.mockImplementation(async () => ({ ...held.project, _etag: `"r${held.revision}"` }));
  api.openCollection.mockImplementation(becomes(OPEN, { id: "a1", page: "zone_audio", not_running: [] }));
  api.keepChangedCollection.mockImplementation(becomes(CLOSED, ANSWER));
  api.takeOutAddedCollection.mockImplementation(becomes(CLOSED, ANSWER));
  api.planTakeOut.mockResolvedValue(ANSWER);
  api.listCollections.mockResolvedValue({ collections: [summary({ version: "v2" })], unusable: [] });
  useUIBuilderStore.setState({ undoStack: [], redoStack: [], stepping: false, selectedPageId: "home", selectedElementIds: [], previewMode: false });
  useCollectionsStore.setState({ adding: null, busy: null, closing: null, collections: [summary()], unusable: [] });
  useToastStore.setState({ toasts: [] });
});

describe("opening one", () => {
  it("goes to the page it is on, in the version that is listed", async () => {
    await editCollection(summary());
    expect(api.openCollection).toHaveBeenCalledExactlyOnceWith("c1", { id: expect.any(String), version: "v1" }, '"r1"');
    expect(builder().selectedPageId).toBe("zone_audio");
    expect(editWith(useProjectStore.getState().project, "page", "zone_audio")).toMatchObject(EDIT);
    expect(editWith(useProjectStore.getState().project, "page", "home")).toBeUndefined();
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

  it("opens it afresh when its page was deleted", async () => {
    startsWith({ ...CLOSED, added_collections: [record] });
    expect(editOf(useProjectStore.getState().project, "c1")).toBeUndefined();
    await editCollection(summary());
    expect(api.openCollection).toHaveBeenCalledOnce();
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
  const move = () => builder().pushUndo({ pages: CLOSED.ui.pages }, "Move");

  it.each([["saved", saveEdit], ["cancelled", cancelEdit]])("goes back to the page and the undo history from before, once %s", async (_how, close) => {
    move();
    await editCollection(summary());
    expect(undoes()).toEqual([]);
    builder().pushUndo({ pages: OPEN.ui.pages }, "Label");
    await close(EDIT);
    expect(builder().selectedPageId).toBe("home");
    expect(undoes()).toEqual(["Move"]);
  });

  it("drops the undo history when something else was changed meanwhile", async () => {
    move();
    await editCollection(summary());
    api.keepChangedCollection.mockImplementation(becomes(projectOf({ home: ["hello", "new"] }), ANSWER));
    await saveEdit(EDIT);
    expect(undoes()).toEqual([]);
  });

  it("says that it is saved and that projects with it are not changed, and lists it as it is now", async () => {
    startsWith(OPEN);
    await saveEdit(EDIT);
    expect(api.keepChangedCollection).toHaveBeenCalledExactlyOnceWith("a1", false, '"r1"');
    expect(said()).toEqual(["Zone audio was saved. Projects that already have it did not change."]);
    await vi.waitFor(() => expect(collections().collections[0].version).toBe("v2"));
  });

  it("asks before it is saved without something, and then saves it", async () => {
    startsWith(OPEN);
    api.keepChangedCollection.mockRejectedValueOnce(refused(409, { code: "stays_behind", detail: "x", left_out: LEFT_OUT }));
    await saveEdit(EDIT);
    expect(collections().closing).toEqual({ ...EDIT, without: LEFT_OUT });
    expect(said()).toEqual([]);
    await saveEdit(EDIT, true);
    expect(api.keepChangedCollection).toHaveBeenLastCalledWith("a1", true, '"r1"');
    expect(collections().closing).toBeNull();
  });

  it("stays open with nothing on its page, saying what to do", async () => {
    startsWith(OPEN);
    api.keepChangedCollection.mockRejectedValue(refused(422, { code: "nothing_to_save", detail: "x" }));
    await saveEdit(EDIT);
    expect(said()).toEqual(["There is nothing left in it to save. Add a control to its page, or choose Cancel."]);
    expect(editOf(useProjectStore.getState().project, "c1")).toBeDefined();
  });

  it("asks before changes are dropped, and then drops them", async () => {
    startsWith(OPEN);
    api.planTakeOut.mockResolvedValue({ ...ANSWER, changed: 2 });
    await cancelEdit(EDIT);
    expect(collections().closing).toEqual({ ...EDIT, without: null });
    expect(api.takeOutAddedCollection).not.toHaveBeenCalled();
    await cancelEdit(EDIT, true);
    expect(api.takeOutAddedCollection).toHaveBeenCalledExactlyOnceWith("a1", true, '"r1"');
    expect(collections().closing).toBeNull();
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
