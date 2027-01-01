import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import type { CollectionAdd, CollectionAdded, CollectionAnswers, Stays } from "../api/collectionsClient";
import { added, cameIn, choice, leftToDo, projectOf, refused, summary } from "../test/collectionFixtures";

// Adding a collection, taking it out and connecting it, as this tab asks the
// server: what it waits for, what it asks again when no answer comes, what it
// selects and says after, and what undo and redo do with it. The stores are
// the real ones; the server is a small one that keeps a project, unless a
// test says what it answers.

const { api, getProject, saveProject } = vi.hoisted(() => ({
  api: {
    addCollectionToProject: vi.fn(),
    takeOutAddedCollection: vi.fn(),
    connectAddedCollection: vi.fn(),
    checkedAddedCollection: vi.fn(),
    listAllInCollection: vi.fn(),
    undoCollectionChange: vi.fn(),
    collectionQuestions: vi.fn(),
    listCollections: vi.fn(),
    planTakeOut: vi.fn(),
  },
  getProject: vi.fn(),
  saveProject: vi.fn(),
}));
vi.mock("../api/collectionsClient", async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock("../api/restClient", () => ({ getProject, saveProject, ConflictError: class ConflictError extends Error {} }));

import { useBuilderSidebarStore } from "./builderSidebarStore";
import { addCollection, addInTurn, connectAdded, listAll, markChecked, planRemoval, removeAdded, showAdded, showPart, tryToAdd } from "./collectionChanges";
import { useCollectionsStore } from "./collectionsStore";
import { useNavigationStore } from "./navigationStore";
import { useProjectStore } from "./projectStore";
import { useShownBindings } from "./shownBindings";
import { useToastStore, type Toast } from "./toastStore";
import { useUIBuilderStore } from "./uiBuilderStore";

const HOME = { page: "home", container: "" };
const LEVEL = { kind: "control" as const, name: "Level" };
const BEFORE = projectOf({ home: ["hello"] });
const AFTER = projectOf({ home: ["hello", "box", "box>level", "mute"], other: ["lamp"] });
const PARTS = { control: ["box", "level", "mute"], macro: ["start"] };
/** What the server connected an add to, and a zone it settled by itself when it was connected later. */
const ON = { "device:mixer": "east", "child:mixer:zone:02": "05" };
const ZONE = { "child:not_connected_mixer:zone:02": "06" };
const NO_ANSWER = new TypeError("Failed to fetch");
const CONFLICT = refused(409, { code: "conflict", detail: "x" });
const CHANGED = refused(409, { code: "changed", detail: "This collection has been changed since. Try again." });

const builder = () => useUIBuilderStore.getState();
const collections = () => useCollectionsStore.getState();
/** Every message shown, those that have gone again included. */
const toasts = new Map<string, Toast>();
useToastStore.subscribe((s) => s.toasts.forEach((toast) => toasts.set(toast.id, toast)));
const said = () => [...toasts.values()].map((t) => t.message);
const entries = () => ({ undo: builder().undoStack.map((e) => e.description), redo: builder().redoStack.map((e) => e.description) });
const sent = (call: number) => api.addCollectionToProject.mock.calls[call] as [string, CollectionAdd, string | null];

/** The project the server has. Like the real one it answers the last change
 *  made to it the same again. */
const server = {
  revision: 1,
  last: { asked: "", revision: 0, answer: {} as object },
  once<T extends object>(asked: string, make: () => T): T {
    if (this.last.asked === asked && this.last.revision === this.revision) return this.last.answer as T;
    const answer = make();
    this.last = { asked, revision: this.revision, answer };
    return answer;
  },
  added: new Map<string, Record<string, unknown>>(),
  get etag() { return `"r${this.revision}"`; },
  /** Somebody else changes the project. */
  moves() { this.revision += 1; },
  add(_id: string, { id }: CollectionAdd) {
    return this.once(`add ${id}`, () => {
      if (this.added.has(id)) return cameIn({ id, parts: PARTS, connected: null, revision: "" });
      this.added.set(id, {});
      this.revision += 1;
      return cameIn({ id, parts: PARTS, connected: ON, revision: `r${this.revision}` });
    });
  },
  takeOut(id: string) {
    return this.once(`take out ${id}`, () => {
      if (!this.added.delete(id)) throw refused(404, { detail: "That collection is no longer in this project." });
      this.revision += 1;
      return { goes: [LEVEL], stays: [] as Stays[], undo: `out ${id}`, not_running: [], revision: `r${this.revision}` };
    });
  },
  connect(id: string, answers: CollectionAnswers) {
    return this.once(`connect ${id}`, () => {
      this.added.set(id, {});
      this.revision += 1;
      return { ...cameIn({ id, connected: { ...answers, ...ZONE } }), undo: `on ${id}`, revision: `r${this.revision}` };
    });
  },
  undo(change: string) {
    const [what, id] = change.split(" ");
    this.added.set(id, what === "on" ? { "device:not_connected_mixer": {} } : {});
    this.revision += 1;
    return { not_running: [], revision: `r${this.revision}` };
  },
  project() {
    const records = [...this.added].map(([id, waiting]) => (
      { id, name: "Zone audio", parts: Object.fromEntries(Object.entries(PARTS).map(([kind, ids]) => [kind, Object.fromEntries(ids.map((one) => [one, "m"]))])), waiting }
    ));
    return { ...(this.added.size > 0 ? AFTER : BEFORE), added_collections: records, _etag: this.etag };
  },
};
/** The server does it, and the answer is lost on the way. */
const lost = <A extends unknown[]>(does: (...args: A) => unknown) => async (...args: A) => {
  does(...args);
  throw NO_ANSWER;
};

/** Let the waits between tries pass, and everything under way finish. */
const settle = () => vi.advanceTimersByTimeAsync(10_000);
async function done<T>(work: Promise<T>): Promise<T> {
  await settle();
  return work;
}
const press = async (which: "undo" | "redo") => { builder()[which](); await settle(); };

let day = 0;
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(++day * 86_400_000);
  for (const fn of [...Object.values(api), getProject, saveProject]) fn.mockReset();
  server.revision = 1;
  server.added.clear();
  server.last = { asked: "", revision: 0, answer: {} };
  useProjectStore.setState({
    project: BEFORE, etag: '"r1"', revision: "r1", dirty: false, saving: false, savePending: false, saveRetryIn: null,
    error: null, conflictDetected: false, undoStack: [], redoStack: [],
  } as never);
  useUIBuilderStore.setState({ undoStack: [], redoStack: [], stepping: false, selectedPageId: "home", selectedElementIds: [] });
  useCollectionsStore.setState({ adding: null, busy: null, collections: [], unusable: [], drivers: [], contents: {}, drafts: {} });
  useToastStore.setState({ toasts: [] });
  toasts.clear();
  useShownBindings.setState({ of: null });
  getProject.mockImplementation(async () => server.project());
  api.addCollectionToProject.mockImplementation(async (id, add) => server.add(id, add));
  api.takeOutAddedCollection.mockImplementation(async (id) => server.takeOut(id));
  api.connectAddedCollection.mockImplementation(async (id, answers) => server.connect(id, answers));
  api.undoCollectionChange.mockImplementation(async (change) => server.undo(change));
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
    expect(useProjectStore.getState().project).toMatchObject(AFTER);
    // The container stands for the control in it.
    expect(builder().selectedElementIds).toEqual(["box", "mute"]);
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: [] });
    expect(collections().busy).toBeNull();
    expect(said()).toEqual([]);
  });

  it("adds one for a press made twice, and another once it is pressed again", async () => {
    const added = [addCollection(summary(), HOME), addCollection(summary(), HOME)];
    await Promise.all(added);
    await vi.advanceTimersByTimeAsync(300);
    await addCollection(summary(), HOME);
    expect(server.added.size).toBe(1);
    // The press that was not taken does not put the next one off.
    await vi.advanceTimersByTimeAsync(300);
    await addCollection(summary(), HOME);
    expect(server.added.size).toBe(2);
  });

  it("adds another collection, or the same one in another place, at once", async () => {
    await addCollection(summary(), HOME);
    await addCollection(summary({ id: "c2" }), HOME);
    await addCollection(summary({ id: "c2" }), { ...HOME, x: 40, y: 10 });
    expect(server.added.size).toBe(3);
  });

  it("adds another at once after its questions were answered", async () => {
    api.addCollectionToProject.mockRejectedValueOnce(refused(409, { code: "needs_answer", choices: [choice()] }));
    await addCollection(summary(), HOME);
    await tryToAdd(collections().adding!, { "device:mixer": "east" });
    await addCollection(summary(), HOME);
    expect(server.added.size).toBe(2);
  });

  it("adds one for Add pressed twice in the window", async () => {
    const pending = { collection: summary(), spot: HOME, answers: {}, choosing: false, questions: [choice()], failure: null };
    useCollectionsStore.setState({ adding: pending });
    await done(Promise.all([tryToAdd(pending, {}), tryToAdd(pending, {})]));
    expect(server.added.size).toBe(1);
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
    expect(said()).toEqual(["Your last change is not saved yet, so nothing was added. Save it, then try again."]);
  });

  it("keeps the undo entries made before it", async () => {
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    await done(addCollection(summary(), HOME));
    expect(entries().undo).toEqual(["Move", "Add Zone audio"]);
  });

  it("asks again under the same name when no answer comes", async () => {
    api.addCollectionToProject.mockRejectedValueOnce(NO_ANSWER).mockRejectedValueOnce(refused(502, {}));
    await done(addCollection(summary(), HOME));
    expect(api.addCollectionToProject).toHaveBeenCalledTimes(3);
    expect(new Set([0, 1, 2].map((n) => sent(n)[1].id)).size).toBe(1);
    expect(entries().undo).toHaveLength(1);
  });

  it("keeps the undo entries before it when its answer was lost", async () => {
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    for (let tries = 0; tries < 3; tries++) api.addCollectionToProject.mockImplementationOnce(lost(server.add.bind(server)));
    await done(addCollection(summary(), HOME));
    expect(entries().undo).toEqual(["Move", "Add Zone audio"]);
    expect(said()).toEqual([]);
  });

  it("finds it in the project when no answer ever comes, and it can be undone but not made again", async () => {
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    api.addCollectionToProject.mockImplementation(lost(server.add.bind(server)));
    await done(addCollection(summary(), HOME));
    expect(useProjectStore.getState()).toMatchObject({ project: AFTER, revision: "r2" });
    expect(builder().selectedElementIds).toEqual(["box", "mute"]);
    // Whether somebody else changed the project meanwhile is not known.
    expect(said()).toEqual(["The system did not answer for a moment, so changes made before this can no longer be undone."]);
    await press("undo");
    expect(server.added.size).toBe(0);
    // What it was connected to never came.
    expect(entries()).toEqual({ undo: [], redo: [] });
  });

  it("says why when the project was changed by someone else, and works the next time", async () => {
    server.moves();
    api.addCollectionToProject.mockRejectedValueOnce(CONFLICT);
    await done(addCollection(summary(), HOME));
    expect(said()).toEqual(["The project was just changed somewhere else, so nothing was added. Try again."]);
    expect(entries().undo).toEqual([]);
    await done(addCollection(summary(), HOME));
    expect(sent(1)[2]).toBe('"r2"');
    expect(entries().undo).toEqual(["Add Zone audio"]);
  });

  it("drops earlier undo entries when someone else's change came in with it, keeping its own", async () => {
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    api.addCollectionToProject.mockImplementationOnce(async (id, add) => {
      const answer = server.add(id, add);
      server.moves();
      return answer;
    });
    await done(addCollection(summary(), HOME));
    expect(entries().undo).toEqual(["Add Zone audio"]);
    expect(said()).toEqual([expect.stringMatching(/Undo history was cleared/)]);
  });

  it("opens the questions, keeps a failure in their window, and adds with the answers", async () => {
    const asks = [choice()];
    const NEEDS = refused(409, { code: "needs_answer", choices: asks });
    api.addCollectionToProject.mockRejectedValueOnce(NEEDS);
    await done(addCollection(summary(), HOME));
    expect(collections().adding).toMatchObject({ questions: asks, failure: null, spot: HOME });

    api.addCollectionToProject.mockRejectedValueOnce(refused(507, { detail: "The disk is full." }));
    await done(tryToAdd(collections().adding!, { "device:mixer": "east" }));
    expect(collections().adding).toMatchObject({ questions: asks, failure: "The disk is full." });
    expect(said()).toEqual([]);

    // Asked again: what it was to connect to went in the meantime.
    api.addCollectionToProject.mockRejectedValueOnce(NEEDS);
    await done(tryToAdd(collections().adding!, { "device:mixer": "east" }));
    expect(collections().adding).toMatchObject({ failure: "Something this connects to was just changed. Check these, then choose Add." });

    await done(tryToAdd(collections().adding!, { "device:mixer": "east" }));
    expect(sent(3)[1].answers).toEqual({ "device:mixer": "east" });
    expect(collections().adding).toBeNull();
  });

  it("shows the scripts of one that came in a file before anything is sent", async () => {
    await done(addCollection(summary({ unread: true }), HOME));
    expect(api.addCollectionToProject).not.toHaveBeenCalled();
    expect(collections().adding).toMatchObject({ questions: null });
  });

  it("takes up the collection as it is now when it was replaced since, its scripts to be read again", async () => {
    const now = summary({ version: "v2", unread: true });
    api.listCollections.mockResolvedValue({ collections: [now], unusable: [], drivers: [] });
    api.addCollectionToProject.mockRejectedValueOnce(CHANGED);
    const pending = { collection: summary(), spot: HOME, answers: {}, choosing: false, questions: [choice()], failure: null };
    useCollectionsStore.setState({ adding: pending });
    await done(tryToAdd(pending, {}));
    expect(collections().adding).toMatchObject({
      collection: now, questions: null, failure: "This collection has been changed since. Try again.",
    });
    await done(tryToAdd(collections().adding!, {}));
    expect(sent(1)[1].version).toBe("v2");
  });

  it("says how much is left to do, shows the first control it is on, and says what could not start", async () => {
    const onLamp = leftToDo("Lamp");
    api.addCollectionToProject.mockResolvedValue(cameIn({
      waiting: [{ ...choice(), controls: [] }], problems: [onLamp], to_check: [onLamp],
      not_running: [{ kind: "script", id: "room", detail: "room.py could not start." }],
    }));
    await done(addCollection(summary(), HOME));
    expect(said()).toEqual(["room.py could not start.", "Zone audio was added. 3 things are left to do."]);
    useProjectStore.setState({ project: AFTER });
    useUIBuilderStore.setState({ previewMode: true });
    [...toasts.values()].at(-1)!.action!.run();
    expect(builder()).toMatchObject({ previewMode: false, selectedPageId: "other", selectedElementIds: ["lamp"] });
  });

  it.each<[string, Partial<CollectionAdded>, string]>([
    ["at all", { is_apart: true, no_room: ["landscape"] }, "on home, so it is on a page of its own"],
    ["in portrait alone", { is_apart: true, no_room: ["portrait"] }, "on home in portrait, so it is on a page of its own"],
    ["in portrait, where it was dropped", { no_room: ["portrait"] }, "on home in portrait, so it covers other controls there"],
  ])("says what was done with no room for it %s", async (_where, over, says) => {
    api.addCollectionToProject.mockResolvedValueOnce(cameIn(over)).mockResolvedValueOnce(cameIn({ ...over, problems: [leftToDo("Lamp")] }));
    await done(addCollection(summary(), HOME));
    await done(addCollection(summary(), HOME));
    const came = `Zone audio was added. There is not enough room for it ${says}.`;
    expect(said()).toEqual([came, `${came} 1 thing is left to do.`]);
  });

  it("takes the message away once Show is pressed", async () => {
    api.addCollectionToProject.mockResolvedValue(cameIn({ to_check: [leftToDo("Lamp")] }));
    await done(addCollection(summary(), HOME));
    useToastStore.getState().toasts[0].action!.run();
    expect(useToastStore.getState().toasts).toEqual([]);
  });

  it("shows the list of what was added for what is left to do on no control", async () => {
    api.addCollectionToProject.mockResolvedValue(cameIn({ to_check: [leftToDo("Zone 02", { kind: "", id: "", controls: [] })] }));
    await done(addCollection(summary(), HOME));
    useBuilderSidebarStore.setState({ open: false, tab: "elements" });
    [...toasts.values()].at(-1)!.action!.run();
    expect(useBuilderSidebarStore.getState()).toMatchObject({ open: true, tab: "collections" });
    expect(collections().addedOpen).toBe(true);
  });

  it("asks for everything there is to choose first when the person is choosing", async () => {
    const all = [choice({ chosen: "east", ask: false })];
    api.collectionQuestions.mockResolvedValue(all);
    await done(addCollection(summary(), HOME, { choosing: true }));
    expect(api.addCollectionToProject).not.toHaveBeenCalled();
    expect(collections().adding).toMatchObject({ choosing: true, questions: all });
    await done(tryToAdd(collections().adding!, { "device:mixer": "west" }));
    expect(sent(0)[1].answers).toEqual({ "device:mixer": "west" });
    expect(collections().adding).toBeNull();
  });

  it("opens the UI Builder on all of it when it is asked to, with what is answered already", async () => {
    useNavigationStore.setState({ activeView: "devices" });
    builder().setPreviewMode(true);
    await done(addCollection(summary(), HOME, { opens: true, answers: { "device:mixer": "east" } }));
    expect(sent(0)[1].answers).toEqual({ "device:mixer": "east" });
    expect(useNavigationStore.getState().activeView).toBe("ui-builder");
    expect(builder()).toMatchObject({ previewMode: false, wholePageAsked: true, selectedPageId: "home" });
  });

  it("opens the UI Builder only once what it asks is answered", async () => {
    useNavigationStore.setState({ activeView: "devices" });
    api.addCollectionToProject.mockRejectedValueOnce(refused(422, { code: "needs_answer", detail: "x", choices: [choice()] }));
    await done(addCollection(summary(), HOME, { opens: true }));
    expect(useNavigationStore.getState().activeView).toBe("devices");
    await done(tryToAdd(collections().adding!, { "device:mixer": "west" }));
    expect(useNavigationStore.getState().activeView).toBe("ui-builder");
  });

  it.each<[string, () => unknown]>([
    ["answered", () => tryToAdd(collections().adding!, { "device:mixer": "west" })],
    ["closed without adding it", () => collections().stopAdding()],
  ])("adds several in turn, the next once what the one before asks is %s", async (_how, settle) => {
    const [first, second] = [summary({ id: "c1" }), summary({ id: "c2" })];
    api.addCollectionToProject.mockRejectedValueOnce(refused(422, { code: "needs_answer", detail: "x", choices: [choice()] }));
    const all = addInTurn([[first, HOME], [second, HOME]]);
    await vi.waitFor(() => expect(collections().adding).toMatchObject({ collection: first, questions: [choice()] }));
    expect(api.addCollectionToProject).toHaveBeenCalledTimes(1);
    await done(Promise.resolve(settle()));
    await done(all);
    expect(sent(api.addCollectionToProject.mock.calls.length - 1)[0]).toBe("c2");
    expect(collections().adding).toBeNull();
  });

  it("forgets what was picked once it is added, but not how a make of device was answered", async () => {
    const draft = { answers: { "device:mixer": "east" }, byDevice: { "device:mixer=east": ON }, byMake: { "device:mixer=Rival": { "do:mixer:mute": "off" } } };
    collections().keepDraft("add c1", draft);
    api.addCollectionToProject.mockRejectedValueOnce(refused(507, { detail: "The disk is full." }));
    const pending = { collection: summary(), spot: HOME, answers: {}, choosing: false, questions: [choice()], failure: null };
    await done(tryToAdd(pending, draft.answers));
    expect(collections().drafts["add c1"]).toEqual(draft);
    await done(tryToAdd(pending, draft.answers));
    expect(collections().drafts["add c1"]).toEqual({ answers: {}, byDevice: {}, byMake: draft.byMake });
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
    api.addCollectionToProject.mockImplementation(async (id, add) => ({ ...server.add(id, add), parts: { page: ["other"] } }));
    await done(addCollection(summary(), HOME));
    expect(builder().selectedPageId).toBe("other");
  });
});

describe("undo and redo", () => {
  beforeEach(async () => { await done(addCollection(summary(), HOME)); });

  it("takes it out on the server and has it added again as it was asked for", async () => {
    await press("undo");
    expect(api.takeOutAddedCollection).toHaveBeenCalledWith(sent(0)[1].id, false, '"r2"');
    expect(useProjectStore.getState().project).toMatchObject(BEFORE);
    // Nothing that is gone stays selected.
    expect(builder().selectedElementIds).toEqual([]);
    expect(entries()).toEqual({ undo: [], redo: ["Add Zone audio"] });
    await press("redo");
    // On what it was on, what nobody was asked about included.
    expect(sent(1)[1]).toEqual({ ...sent(0)[1], answers: ON });
    expect(sent(1)[2]).toBe('"r3"');
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: [] });
    expect(builder().selectedElementIds).toEqual(["box", "mute"]);
  });

  const undoBoth = async () => {
    saveProject.mockImplementation(async () => ({ etag: server.etag }));
    builder().pushUndo({ pages: AFTER.ui.pages }, "Move");
    await press("undo");
    await press("undo");
    expect(entries().redo).toEqual(["Move", "Add Zone audio"]);
  };

  it("drops what was undone after it when it comes back under other names, and says so", async () => {
    await undoBoth();
    api.addCollectionToProject.mockImplementation(async (id, add) => ({ ...server.add(id, add), parts: { control: ["box", "level", "mute"], macro: ["start_2"] } }));
    await press("redo");
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: [] });
    expect(said()).toEqual(["Zone audio was added again, but not quite as it was, so changes made after it can no longer be redone."]);
  });

  it("keeps what was undone after it when it comes back the same", async () => {
    await undoBoth();
    await press("redo");
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: ["Move"] });
    expect(said()).toEqual([]);
  });

  it("says which parts stay because someone changed them, and drops the history that no longer fits", async () => {
    api.takeOutAddedCollection.mockImplementation(async (id) => (
      { ...server.takeOut(id), goes: [], stays: [{ kind: "control", name: "Mute", why: "It has been changed since it was added." }] }
    ));
    await press("undo");
    expect(said()).toEqual(["Part of Zone audio stays in the project.\nMute: It has been changed since it was added."]);
    expect(entries()).toEqual({ undo: [], redo: [] });
  });

  it("keeps its place in the history when it could not be taken out", async () => {
    api.takeOutAddedCollection.mockRejectedValueOnce(CONFLICT);
    await press("undo");
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: [] });
    expect(said()).toEqual(["The project was just changed somewhere else, so it is still in the project. Try again."]);
    await press("undo");
    expect(server.added.size).toBe(0);
  });

  it("counts one taken out with its answer lost as taken out", async () => {
    api.takeOutAddedCollection.mockImplementationOnce(lost((id: string) => server.takeOut(id)));
    await press("undo");
    expect(entries()).toEqual({ undo: [], redo: ["Add Zone audio"] });
    expect(said()).toEqual([]);
  });

  it("says what stayed when no answer to taking it out ever comes", async () => {
    api.takeOutAddedCollection.mockImplementation(lost((id: string) => server.takeOut(id)));
    getProject.mockImplementation(async () => ({ ...server.project(), ...projectOf({ home: ["hello", "mute"] }) }));
    await press("undo");
    expect(said()).toEqual(["Part of Zone audio stays in the project.\nmute: It has been changed, or something else uses it."]);
    expect(entries()).toEqual({ undo: [], redo: [] });
  });

  it("goes on past one that somebody else took out", async () => {
    useUIBuilderStore.setState((s) => ({ undoStack: [{ description: "Rename", snapshot: { macros: [] } }, ...s.undoStack] }));
    server.added.clear();
    await press("undo");
    expect(entries()).toEqual({ undo: ["Rename"], redo: ["Add Zone audio"] });
    expect(said()).toEqual([]);
  });

  it("does not make one again in another project", async () => {
    await press("undo");
    const other = { ...BEFORE, project: { uuid: "another" } } as unknown as typeof BEFORE;
    expect(builder().clearUndoHistoryIfStale(useProjectStore.getState().project, other, ["macros"])).toBe(true);
    expect(entries()).toEqual({ undo: [], redo: [] });
  });

  it("adds the collection as it is now when it was described or replaced since", async () => {
    await press("undo");
    api.listCollections.mockResolvedValue({ collections: [summary({ version: "v2", description: "For bars" })], unusable: [], drivers: [] });
    api.addCollectionToProject.mockRejectedValueOnce(CHANGED);
    await press("redo");
    expect(sent(2)[1]).toMatchObject({ version: "v2", page: "home", answers: ON });
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: [] });
    expect(said()).toEqual([]);
  });

  it("asks what it connects to when that has gone since", async () => {
    await press("undo");
    api.addCollectionToProject.mockRejectedValueOnce(refused(409, { code: "needs_answer", choices: [choice()] }));
    await press("redo");
    expect(collections().adding).toMatchObject({ questions: [choice()], spot: HOME, failure: null });
    expect(entries()).toEqual({ undo: [], redo: [] });
    // What is still there stays as it was; the zones of another mixer are worked out again.
    await done(tryToAdd(collections().adding!, { "device:display": "wall" }));
    expect(sent(2)[1].answers).toEqual({ ...ON, "device:display": "wall" });
    await done(tryToAdd({ ...collections().adding!, collection: summary(), spot: HOME, answers: ON }, { "device:mixer": "west" }));
    expect(sent(3)[1].answers).toEqual({ "device:mixer": "west" });
  });

  it("says a collection that was deleted cannot be made again, and stops offering it", async () => {
    await press("undo");
    api.addCollectionToProject.mockRejectedValue(refused(404, { detail: "That collection is no longer here." }));
    await press("redo");
    expect(said()).toEqual(["That collection is no longer here."]);
    expect(entries()).toEqual({ undo: [], redo: [] });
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

  it("shows the control, macro or script that something is about", () => {
    useProjectStore.setState({ project: AFTER });
    const navigateTo = vi.fn();
    useNavigationStore.setState({ navigateTo } as never);
    const about = leftToDo("x");
    showPart({ ...about, kind: "control", id: "lamp" });
    expect(builder()).toMatchObject({ selectedPageId: "other", selectedElementIds: ["lamp"] });
    showPart({ ...about, kind: "macro", id: "start" });
    showPart({ ...about, kind: "script", id: "room" });
    showPart({ ...about, kind: "variable", id: "level" });
    expect(navigateTo.mock.calls).toEqual([
      ["macros", { type: "macro", id: "start" }], ["scripts", { type: "script", id: "room" }], ["variables"],
    ]);
  });

  it("takes a note off the list for each it is about, and says why when it cannot", async () => {
    const note = (name: string) => leftToDo(name, { note: "Sends 0 to 100." });
    api.checkedAddedCollection.mockResolvedValueOnce({ not_running: [], revision: "r1" });
    await done(markChecked(added(), [note("Bar"), note("Patio")]));
    const both = { note: "Sends 0 to 100.", names: ["Bar", "Patio"], done: true };
    expect(api.checkedAddedCollection).toHaveBeenCalledExactlyOnceWith("a1", both, '"r1"');
    api.checkedAddedCollection.mockRejectedValue(CONFLICT);
    await done(markChecked(added(), [note("Bar")]));
    expect(said()).toEqual(["The project was just changed somewhere else, so it is still on the list. Try again."]);
  });

  it("lists all a device has in each matrix it is said of, and undoes that", async () => {
    server.added.set("a1", {});
    api.listAllInCollection.mockImplementation(async (id) => ({ ...server.connect(id, {}) }));
    const [routes, other] = [leftToDo("Routes", { list: true }), leftToDo("Other")];
    await done(listAll(added(), [routes, other]));
    expect(api.listAllInCollection).toHaveBeenCalledExactlyOnceWith("a1", "routes", '"r1"');
    expect(entries()).toEqual({ undo: ["List them all in Zone audio"], redo: [] });
    await press("undo");
    expect(api.undoCollectionChange).toHaveBeenCalledExactlyOnceWith("on a1", '"r2"');
    api.listAllInCollection.mockRejectedValue(refused(404, { detail: "There is nothing more to list in this control yet." }));
    await done(listAll(added(), [routes]));
    expect(said()).toContain("There is nothing more to list in this control yet.");
  });

  it("puts a note back on the list when saying it is done is undone", async () => {
    const note = leftToDo("Bar", { note: "Sends 0 to 100." });
    api.checkedAddedCollection.mockResolvedValue({ not_running: [], revision: "r1" });
    await done(markChecked(added(), [note]));
    expect(entries()).toEqual({ undo: ["Checked in Zone audio"], redo: [] });
    await press("undo");
    await press("redo");
    expect(api.checkedAddedCollection.mock.calls.map(([, checked]) => checked.done)).toEqual([true, false, true]);
    expect(entries()).toEqual({ undo: ["Checked in Zone audio"], redo: [] });
  });

  it("asks for a control's actions to be brought into view, and not for a page's, nor where it is chosen", () => {
    useProjectStore.setState({ project: AFTER });
    showPart(leftToDo("Other", { kind: "page" }));
    showPart(leftToDo("Lamp", { choose: true }));
    expect(useShownBindings.getState().of).toBeNull();
    showPart(leftToDo("Lamp"));
    expect(useShownBindings.getState().of).toBe("lamp");
  });

  it("works out what would go once this tab's edits are saved", async () => {
    useProjectStore.setState({ dirty: true });
    saveProject.mockResolvedValue({ etag: '"r2"' });
    api.planTakeOut.mockImplementation(async () => { expect(saveProject).toHaveBeenCalledOnce(); return { goes: [LEVEL], stays: [], changed: 0 }; });
    expect(await done(planRemoval("a1", true))).toEqual({ goes: [LEVEL], stays: [], changed: 0 });
    expect(api.planTakeOut).toHaveBeenCalledExactlyOnceWith("a1", true);
  });

  const ONE = added({ parts: PARTS });

  it("removes one, puts it back when that is undone, and removes it again", async () => {
    server.add("c1", { id: "a1" } as CollectionAdd);
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    expect(await done(removeAdded(ONE, true))).toBeNull();
    expect(api.takeOutAddedCollection.mock.calls[0].slice(0, 2)).toEqual(["a1", true]);
    expect(entries().undo).toEqual(["Move", "Remove Zone audio"]);
    await press("undo");
    expect(api.undoCollectionChange).toHaveBeenCalledExactlyOnceWith("out a1", '"r3"');
    expect(useProjectStore.getState().project).toMatchObject(AFTER);
    expect(builder().selectedElementIds).toEqual(["box", "mute"]);
    await press("redo");
    expect(server.added.size).toBe(0);
    expect(api.takeOutAddedCollection.mock.lastCall!.slice(0, 2)).toEqual(["a1", true]);
    expect(entries()).toEqual({ undo: ["Move", "Remove Zone audio"], redo: [] });
  });

  it("says when removing one can no longer be undone, and drops the history made before it", async () => {
    server.add("c1", { id: "a1" } as CollectionAdd);
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    await done(removeAdded(ONE, false));
    api.undoCollectionChange.mockRejectedValue(refused(404, { detail: "This can no longer be undone." }));
    await press("undo");
    expect(said()).toEqual(["This can no longer be undone."]);
    expect(entries()).toEqual({ undo: [], redo: [] });
  });

  it("answers why one could not be removed, the history kept", async () => {
    server.add("c1", { id: "a1" } as CollectionAdd);
    await useProjectStore.getState().load();
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    api.takeOutAddedCollection.mockRejectedValue(refused(507, { detail: "The disk is full." }));
    expect(await done(removeAdded(ONE, false))).toBe("The disk is full.");
    expect(entries().undo).toEqual(["Move"]);
  });
});

describe("connecting", () => {
  const ANSWERS = { "device:not_connected_mixer": "east" };
  const connect = (id: string) => done(connectAdded(id, "Zone audio", ANSWERS));

  it("is undone by itself, before the add, and redo connects it again", async () => {
    await done(addCollection(summary(), HOME));
    const { id } = sent(0)[1];
    expect(await connect(id)).toBeNull();
    expect(entries().undo).toEqual(["Add Zone audio", "Connect Zone audio"]);
    await press("undo");
    expect(api.undoCollectionChange).toHaveBeenCalledExactlyOnceWith(`on ${id}`, '"r3"');
    expect(server.added.has(id)).toBe(true);
    await press("undo");
    expect(server.added.has(id)).toBe(false);
    await press("redo");
    await press("redo");
    expect(sent(1)[1]).toEqual({ ...sent(0)[1], answers: ON });
    // The second time with the zone nobody was asked about, so it is the same one.
    expect(api.connectAddedCollection.mock.calls.map(([one, answers]) => [one, answers])).toEqual([[id, ANSWERS], [id, { ...ANSWERS, ...ZONE }]]);
    expect(entries()).toEqual({ undo: ["Add Zone audio", "Connect Zone audio"], redo: [] });
  });

  it("says so when redo cannot connect it again", async () => {
    await done(addCollection(summary(), HOME));
    await connect(sent(0)[1].id);
    await press("undo");
    api.connectAddedCollection.mockRejectedValue(refused(409, { code: "changed", detail: "Something you chose is no longer in this project. Choose again." }));
    await press("redo");
    expect(said()).toContain("Something you chose is no longer in this project. Choose again.");
    expect(entries()).toEqual({ undo: ["Add Zone audio"], redo: ["Connect Zone audio"] });
  });

  it("keeps the entries made before it", async () => {
    server.add("c1", { id: "a1" } as CollectionAdd);
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    expect(await connect("a1")).toBeNull();
    expect(entries().undo).toEqual(["Move", "Connect Zone audio"]);
    expect(said()).toEqual(["Zone audio is connected."]);
  });

  it("says so when it cannot be undone, and drops entries that would write a page back as it was before", async () => {
    server.added.set("a1", { "device:not_connected_mixer": {} });
    builder().pushUndo({ pages: BEFORE.ui.pages }, "Move");
    api.connectAddedCollection.mockImplementation(async (id, answers) => ({ ...server.connect(id, answers), undo: "" }));
    expect(await connect("a1")).toBeNull();
    expect(entries().undo).toEqual([]);
    expect(said()).toContain("Changes made before this can no longer be undone.");
  });

  it("forgets what was picked, and says how much is still left to do", async () => {
    server.added.set("a1", { "device:not_connected_mixer": {} });
    collections().keepDraft("connect a1", { answers: ANSWERS, byDevice: {}, byMake: {} });
    api.connectAddedCollection.mockResolvedValue(cameIn({ problems: [leftToDo("Mute")] }));
    expect(await connect("a1")).toBeNull();
    expect(collections().drafts).toEqual({});
    expect(said()).toContain("Saved. 1 thing is left to do in Zone audio.");
  });

  it("answers why it could not", async () => {
    server.added.set("a1", { "device:not_connected_mixer": {} });
    api.connectAddedCollection.mockRejectedValue(refused(422, { detail: "East Mixer is not in this project." }));
    expect(await connect("a1")).toBe("East Mixer is not in this project.");
  });

  it("asks again when the answer was lost, and finds it connected when none ever comes", async () => {
    server.added.set("a1", { "device:not_connected_mixer": {} });
    api.connectAddedCollection.mockImplementationOnce(lost(server.connect.bind(server)));
    expect(await connect("a1")).toBeNull();
    api.connectAddedCollection.mockRejectedValue(NO_ANSWER);
    expect(await connect("a1")).toBeNull();
  });

  it("answers why it was refused, also when somebody else has connected it", async () => {
    server.added.set("a1", {});
    api.connectAddedCollection.mockRejectedValue(CONFLICT);
    expect(await connect("a1")).toBe("The project was just changed somewhere else, so nothing was connected. Try again.");
  });
});
