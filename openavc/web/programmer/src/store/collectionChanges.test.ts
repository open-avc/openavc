import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import type { CollectionAdd } from "../api/collectionsClient";
import { added, cameIn, choice, projectOf, refused, summary } from "../test/collectionFixtures";

// Adding a collection, taking it out and connecting it, as this tab asks the
// server: what it waits for, what it asks again when no answer comes, what it
// selects and says after, and what undo and redo do with it. The stores are
// the real ones; the server is what each test says it answers.

const { api, getProject, saveProject } = vi.hoisted(() => ({
  api: {
    addCollectionToProject: vi.fn(),
    takeOutAddedCollection: vi.fn(),
    connectAddedCollection: vi.fn(),
    listCollections: vi.fn(),
  },
  getProject: vi.fn(),
  saveProject: vi.fn(),
}));
vi.mock("../api/collectionsClient", async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock("../api/restClient", () => ({ getProject, saveProject, ConflictError: class ConflictError extends Error {} }));

import { addCollection, connectAdded, removeAdded, showAdded, tryToAdd } from "./collectionChanges";
import { useCollectionsStore } from "./collectionsStore";
import { useNavigationStore } from "./navigationStore";
import { useProjectStore } from "./projectStore";
import { useToastStore, type Toast } from "./toastStore";
import { useUIBuilderStore } from "./uiBuilderStore";

const HOME = { page: "home", container: "" };
const BEFORE = projectOf({ home: ["hello"] });
const AFTER = projectOf({ home: ["hello", "box", "box>level", "mute"], other: ["lamp"] });
const NO_ANSWER = new TypeError("Failed to fetch");

const builder = () => useUIBuilderStore.getState();
const collections = () => useCollectionsStore.getState();
/** Every message shown, those that have gone again included. */
const toasts = new Map<string, Toast>();
useToastStore.subscribe((s) => s.toasts.forEach((toast) => toasts.set(toast.id, toast)));
const said = () => [...toasts.values()].map((t) => t.message);
const entries = () => ({ undo: builder().undoStack.map((e) => e.description), redo: builder().redoStack.map((e) => e.description) });
const sent = (call: number) => api.addCollectionToProject.mock.calls[call] as [string, CollectionAdd, string | null];

/** Let the waits between tries pass, and everything under way finish. */
const settle = () => vi.advanceTimersByTimeAsync(10_000);
async function done(work: Promise<unknown>) {
  await settle();
  await work;
}

function serverHolds(project: typeof BEFORE, etag: string) {
  getProject.mockResolvedValue({ ...project, _etag: etag });
}

beforeEach(() => {
  vi.useFakeTimers();
  for (const fn of [...Object.values(api), getProject, saveProject]) fn.mockReset();
  useProjectStore.setState({
    project: BEFORE, etag: '"r1"', revision: "r1", dirty: false, saving: false, savePending: false, saveRetryIn: null,
    error: null, conflictDetected: false, undoStack: [], redoStack: [],
  } as never);
  useUIBuilderStore.setState({ undoStack: [], redoStack: [], stepping: false, selectedPageId: "home", selectedElementIds: [] });
  useCollectionsStore.setState({ adding: null, addFailure: null, busy: null, collections: [] });
  useToastStore.setState({ toasts: [] });
  toasts.clear();
  serverHolds(AFTER, '"r2"');
  api.addCollectionToProject.mockResolvedValue(cameIn({ parts: { control: ["box", "level", "mute"], macro: ["start"] } }));
  api.takeOutAddedCollection.mockResolvedValue({ goes: ["Level"], stays: [], not_running: [] });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("adding", () => {
  it("names the project it was asked for against, takes in the one it left, and selects what came", async () => {
    await done(addCollection(summary(), { ...HOME, x: 10, y: 20 }));
    const [id, add, etag] = sent(0);
    expect([id, etag]).toEqual(["c1", '"r1"']);
    expect(add).toMatchObject({ page: "home", x: 10, y: 20, container: "", version: "v1", answers: {} });
    expect(useProjectStore.getState().project).toEqual(AFTER);
    // The container stands for the control in it.
    expect(builder().selectedElementIds).toEqual(["box", "mute"]);
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: [] });
    expect(collections().busy).toBeNull();
    expect(said()).toEqual([]);
  });

  it("waits for this tab's unsaved edit to be saved first", async () => {
    useProjectStore.setState({ dirty: true });
    let saved = false;
    saveProject.mockImplementation(async () => { saved = true; return { etag: '"r1b"' }; });
    api.addCollectionToProject.mockImplementation(async () => { expect(saved).toBe(true); return cameIn(); });
    await done(addCollection(summary(), HOME));
    expect(api.addCollectionToProject).toHaveBeenCalledOnce();
  });

  it("adds nothing while an edit cannot be saved, and says so", async () => {
    useProjectStore.setState({ dirty: true });
    saveProject.mockRejectedValue(refused(507, { detail: "The disk is full." }));
    const work = addCollection(summary(), HOME);
    await vi.advanceTimersByTimeAsync(120_000);
    await work;
    expect(api.addCollectionToProject).not.toHaveBeenCalled();
    expect(collections().addFailure).toBe("Your last change is not saved yet, so nothing was added. Save it, then try again.");
  });

  it("asks again under the same name when no answer comes", async () => {
    api.addCollectionToProject.mockRejectedValueOnce(NO_ANSWER).mockRejectedValueOnce(refused(502, {}));
    await done(addCollection(summary(), HOME));
    expect(api.addCollectionToProject).toHaveBeenCalledTimes(3);
    expect(new Set([0, 1, 2].map((n) => sent(n)[1].id)).size).toBe(1);
    expect(entries().undo).toHaveLength(1);
  });

  it("says why on the tab when the project was changed by someone else, and tries once", async () => {
    api.addCollectionToProject.mockRejectedValue(refused(409, { code: "conflict", detail: "x" }));
    await done(addCollection(summary(), HOME));
    expect(collections().addFailure).toBe("The project was just changed somewhere else, so nothing was added. Try again.");
    expect(api.addCollectionToProject).toHaveBeenCalledOnce();
    expect(entries().undo).toEqual([]);
  });

  it("opens the questions, keeps a failure in their window, and adds with the answers", async () => {
    const asks = [choice()];
    api.addCollectionToProject.mockRejectedValueOnce(refused(409, { code: "needs_answer", questions: asks }));
    await done(addCollection(summary(), HOME));
    expect(collections().adding).toMatchObject({ questions: asks, failure: null, spot: HOME });

    api.addCollectionToProject.mockRejectedValueOnce(refused(507, { detail: "The disk is full." }));
    await done(tryToAdd(collections().adding!, { "device:mixer": "east" }));
    expect(collections().adding).toMatchObject({ questions: asks, failure: "The disk is full." });
    expect(collections().addFailure).toBeNull();

    await done(tryToAdd(collections().adding!, { "device:mixer": "east" }));
    expect(sent(2)[1].answers).toEqual({ "device:mixer": "east" });
    expect(collections().adding).toBeNull();
  });

  it("shows the scripts of one that came in a file before anything is sent", async () => {
    await done(addCollection(summary({ unread: true }), HOME));
    expect(api.addCollectionToProject).not.toHaveBeenCalled();
    expect(collections().adding).toMatchObject({ questions: null });
  });

  it("says what is not connected yet, what to check, and what could not start", async () => {
    api.addCollectionToProject.mockResolvedValue(cameIn({
      waiting: [choice()], to_check: [{ name: "Bar (zone 02)", note: "Kept as saved." }],
      not_running: [{ kind: "script", id: "room", detail: "room.py could not start." }],
    }));
    await done(addCollection(summary(), HOME));
    expect(said()).toEqual([
      "room.py could not start.",
      "Bar (zone 02): Kept as saved.",
      "Zone audio was added. Not connected yet: House Mixer (Acme Mixer). Connect it on the Collections tab.",
    ]);
  });

  it.each([
    [{ macro: ["start"], script: ["room"] }, "Macros", ["macros", { type: "macro", id: "start" }]],
    [{ script: ["room"] }, "Code", ["scripts", { type: "script", id: "room" }]],
  ])("says where one with nothing on a page went, and shows it", async (parts, called, goes) => {
    const navigateTo = vi.fn();
    useNavigationStore.setState({ navigateTo } as never);
    api.addCollectionToProject.mockResolvedValue(cameIn({ parts }));
    await done(addCollection(summary(), HOME));
    const [toast] = [...toasts.values()];
    expect(toast.message).toBe(`Zone audio was added to ${called}.`);
    toast.action!.run();
    expect(navigateTo).toHaveBeenCalledWith(...goes);
  });

  it("opens the page that came", async () => {
    api.addCollectionToProject.mockResolvedValue(cameIn({ parts: { page: ["other"] } }));
    await done(addCollection(summary(), HOME));
    expect(builder().selectedPageId).toBe("other");
  });
});

describe("undo and redo", () => {
  async function addThenUndo() {
    await done(addCollection(summary(), HOME));
    serverHolds(BEFORE, '"r3"');
    builder().undo();
    await settle();
  }

  it("takes it out on the server and has it added again as it was asked for", async () => {
    await addThenUndo();
    expect(api.takeOutAddedCollection).toHaveBeenCalledWith(sent(0)[1].id, '"r2"');
    expect(useProjectStore.getState().project).toEqual(BEFORE);
    // Nothing that is gone stays selected.
    expect(builder().selectedElementIds).toEqual([]);
    expect(entries()).toEqual({ undo: [], redo: ["Add Zone audio"] });

    serverHolds(AFTER, '"r4"');
    builder().redo();
    await settle();
    expect(sent(1)[1]).toEqual(sent(0)[1]);
    expect(sent(1)[2]).toBe('"r3"');
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: [] });
  });

  it("says which parts stay because someone changed them, and drops the history that no longer fits", async () => {
    api.takeOutAddedCollection.mockResolvedValue({
      goes: [], stays: [{ name: "Mute", why: "It has been changed since it was added." }], not_running: [],
    });
    await addThenUndo();
    expect(said()).toEqual(["Part of Zone audio stays in the project.\nMute: It has been changed since it was added."]);
    expect(entries()).toEqual({ undo: [], redo: [] });
  });

  it("keeps its place in the history when it could not be taken out", async () => {
    api.takeOutAddedCollection.mockRejectedValue(refused(409, { code: "conflict" }));
    await addThenUndo();
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: [] });
    expect(said()).toEqual(["The project was just changed somewhere else, so it is still in the project. Try again."]);
  });

  it("counts one that is gone when it asks again as taken out the first time", async () => {
    api.takeOutAddedCollection.mockRejectedValueOnce(NO_ANSWER).mockRejectedValueOnce(refused(404, { detail: "Gone." }));
    await addThenUndo();
    expect(entries()).toEqual({ undo: [], redo: ["Add Zone audio"] });
    expect(said()).toEqual([]);
  });

  it("says one that was never there is gone", async () => {
    api.takeOutAddedCollection.mockRejectedValue(refused(404, { detail: "That collection is no longer in this project." }));
    await addThenUndo();
    expect(said()).toEqual(["That collection is no longer in this project."]);
  });
});

describe("the list of what was added", () => {
  it("shows one on its page, or in its view", () => {
    useProjectStore.setState({ project: AFTER });
    showAdded(added({ parts: { control: ["lamp"] } }));
    expect(builder()).toMatchObject({ selectedPageId: "other", selectedElementIds: ["lamp"] });
    const navigateTo = vi.fn();
    useNavigationStore.setState({ navigateTo } as never);
    showAdded(added({ parts: { macro: ["start"] } }));
    expect(navigateTo).toHaveBeenCalledWith("macros", { type: "macro", id: "start" });
  });

  it("removes one and the history made while it was there", async () => {
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    const work = removeAdded("a1", "Zone audio");
    await settle();
    expect(await work).toBeNull();
    expect(entries().undo).toEqual([]);
  });

  it("answers why one could not be removed, the history kept", async () => {
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    api.takeOutAddedCollection.mockRejectedValue(refused(409, { code: "conflict" }));
    const work = removeAdded("a1", "Zone audio");
    await settle();
    expect(await work).toBe("The project was just changed somewhere else, so nothing was removed. Try again.");
    expect(entries().undo).toEqual(["Move"]);
  });
});

describe("connecting", () => {
  const ANSWERS = { "device:mixer": "east" };
  const connect = async (id: string) => {
    const work = connectAdded(id, "Zone audio", ANSWERS);
    await settle();
    return work;
  };
  beforeEach(() => { api.connectAddedCollection.mockResolvedValue({ waiting: [], not_running: [] }); });

  it("is part of the add right after it, and redo adds it connected", async () => {
    await done(addCollection(summary(), HOME));
    const { id } = sent(0)[1];
    serverHolds(projectOf({ home: ["hello", "level"] }), '"r3"');
    expect(await connect(id)).toBeNull();
    expect(entries().undo).toEqual(["Add Zone audio"]);
    builder().undo();
    await settle();
    builder().redo();
    await settle();
    expect(sent(1)[1]).toMatchObject({ id, answers: ANSWERS });
  });

  it("drops entries that would write a page back as it was before", async () => {
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    expect(await connect("a1")).toBeNull();
    expect(entries().undo).toEqual([]);
  });

  it("answers why it could not", async () => {
    api.connectAddedCollection.mockRejectedValue(refused(422, { detail: "East Mixer is not in this project." }));
    expect(await connect("a1")).toBe("East Mixer is not in this project.");
  });
});
