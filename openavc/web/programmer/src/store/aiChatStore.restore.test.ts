import { describe, it, expect, vi, beforeEach } from "vitest";
import type { ProjectConfig } from "../api/types";

// The assistant's Undo (and Revert all) has the system put back the copy of
// the project it kept before a reply, files included, then reloads the tab's
// copy from the server. An edit the tab has not saved yet is in neither, so
// the reload would throw it away without a word. The Undo stops at it instead:
// nothing is asked of the system, and the chat says why.

const { getProject, restoreUndoPoint } = vi.hoisted(() => ({
  getProject: vi.fn(),
  restoreUndoPoint: vi.fn(),
}));

vi.mock("../api/restClient", () => ({ getProject, restoreUndoPoint }));

const { useAIChatStore, RESTORE_STOPPED_AT_UNSAVED } = await import("./aiChatStore");
const { useProjectStore } = await import("./projectStore");

const named = (name: string) =>
  ({ openavc_version: "0.17.0", project: { name } }) as unknown as ProjectConfig;

const ON_THE_SERVER = named("After the reply");
const EDITED_IN_THE_TAB = named("Edited in the tab");

const MESSAGES = [
  { id: "u1", role: "user" as const, content: "Add a projector", createdAt: "" },
  { id: "a1", role: "assistant" as const, content: "Added it", createdAt: "" },
];
const UNDO_STACK = [{ messageId: "a1", point: { id: "copy-1" } }];

const CLEAN = {
  dirty: false,
  savePending: false,
  saving: false,
  saveRetryIn: null,
  error: null,
  conflictDetected: false,
};

/** Each way the tab can hold an edit the server does not have. */
const UNSAVED = {
  "waiting on its save timer": { dirty: true, savePending: true },
  "being saved": { dirty: true, saving: true },
  "waiting to be tried again": { dirty: true, saveRetryIn: 2 },
  "left by a failed save": { dirty: true, error: "The disk is full." },
  "left by a version conflict": { dirty: true, conflictDetected: true, error: "Another session saved." },
  "not yet handed to a save": { dirty: true },
};

beforeEach(() => {
  getProject.mockReset();
  restoreUndoPoint.mockReset();
  getProject.mockResolvedValue({ ...ON_THE_SERVER, _etag: '"r7"' });
  restoreUndoPoint.mockResolvedValue(undefined);
  useProjectStore.setState({
    ...CLEAN,
    project: ON_THE_SERVER,
    etag: '"r7"',
    loading: false,
    loadError: null,
  });
  useAIChatStore.setState({ messages: MESSAGES, undoStack: UNDO_STACK, error: null, suggestions: [] });
});

const restores = {
  "Undo": () => useAIChatStore.getState().undoMessage("a1"),
  "Revert all": () => useAIChatStore.getState().revertAll(),
};

describe.each(Object.entries(restores))("the assistant's %s", (_name, restore) => {
  it.each(Object.entries(UNSAVED))("stops at an edit %s, changing nothing", async (_stage, unsaved) => {
    useProjectStore.setState({ project: EDITED_IN_THE_TAB, ...unsaved });

    await restore();

    expect(restoreUndoPoint).not.toHaveBeenCalled();
    expect(useProjectStore.getState().project).toEqual(EDITED_IN_THE_TAB);
    expect(useProjectStore.getState().dirty).toBe(true);
    expect(useAIChatStore.getState().undoStack).toEqual(UNDO_STACK);
    expect(useAIChatStore.getState().messages).toEqual(MESSAGES);
    expect(useAIChatStore.getState().error).toBe(RESTORE_STOPPED_AT_UNSAVED);
  });

  it("has the system put its copy back, and loads that, when nothing is unsaved", async () => {
    await restore();

    expect(restoreUndoPoint).toHaveBeenCalledExactlyOnceWith({ id: "copy-1" }, '"r7"');
    expect(getProject).toHaveBeenCalledTimes(2);
    expect(useProjectStore.getState().etag).toBe('"r7"');
    expect(useAIChatStore.getState().undoStack).toEqual([]);
    expect(useAIChatStore.getState().error).toBeNull();
  });

  it("says why when the system refuses, and keeps the reply and its Undo", async () => {
    restoreUndoPoint.mockRejectedValue(new Error("Another project has been opened."));

    await restore();

    expect(useAIChatStore.getState().error).toContain("Another project has been opened.");
    expect(useAIChatStore.getState().undoStack).toEqual(UNDO_STACK);
    expect(useAIChatStore.getState().messages).toEqual(MESSAGES);
  });

  it("keeps an edit made while the project was going back, rather than reloading over it", async () => {
    restoreUndoPoint.mockImplementation(async () => {
      useProjectStore.setState({ project: EDITED_IN_THE_TAB, dirty: true, savePending: true });
    });

    await restore();

    expect(restoreUndoPoint).toHaveBeenCalledTimes(1);
    expect(getProject).toHaveBeenCalledTimes(1);
    expect(useProjectStore.getState().project).toEqual(EDITED_IN_THE_TAB);
    expect(useProjectStore.getState().dirty).toBe(true);
    // The system went back: the reply is undone on the server whatever the tab
    // does next, and the edit's own save then meets it as a conflict.
    expect(useAIChatStore.getState().undoStack).toEqual([]);
  });
});
