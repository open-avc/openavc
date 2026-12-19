import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import type { ProjectConfig } from "../api/types";

/**
 * A project save refused because the project changed on the system since this
 * page loaded it: Reload Theirs, Save Mine Over It, or Keep Editing. The
 * project saves itself after every edit, so after Keep Editing no save goes
 * out on its own (each would be refused the same way); one asked for puts the
 * choice back on screen.
 */

const { saveProject, getProject } = vi.hoisted(() => ({
  saveProject: vi.fn(),
  getProject: vi.fn(),
}));

class ConflictError extends Error {
  constructor(message: string, readonly revision: string | null = null) {
    super(message);
  }
}

vi.mock("../api/restClient", () => ({ saveProject, getProject, ConflictError }));

const { useProjectStore } = await import("./projectStore");

const MINE = { openavc_version: "0.19.0", project: { id: "p", name: "Mine" } } as unknown as ProjectConfig;
const THEIRS = { openavc_version: "0.19.0", project: { id: "p", name: "Theirs" } } as unknown as ProjectConfig;
const SENTENCE = "Project was modified by another session. Reload to see the latest changes.";

const store = () => useProjectStore.getState();

beforeEach(() => {
  vi.useFakeTimers();
  saveProject.mockReset();
  getProject.mockReset();
  useProjectStore.setState({
    project: MINE,
    etag: '"a-1"',
    revision: "a-1",
    dirty: true,
    saving: false,
    savePending: false,
    error: null,
    conflictDetected: false,
    conflictRevision: null,
    conflictChoiceOpen: false,
  });
});

afterEach(() => {
  vi.useRealTimers();
});

/** A save refused because the system now holds `revision`. */
async function refusedSave(revision = "a-2"): Promise<void> {
  saveProject.mockRejectedValueOnce(new ConflictError(SENTENCE, revision));
  await store().save();
}

describe("a project save refused because the project changed elsewhere", () => {
  it("puts the choice on screen with the revision saved now, the edit kept", async () => {
    await refusedSave("a-2");
    expect(store()).toMatchObject({
      conflictDetected: true,
      conflictChoiceOpen: true,
      conflictRevision: "a-2",
      error: SENTENCE,
      dirty: true,
      project: MINE,
    });
  });

  it("Keep Editing closes the choice and keeps the edit, and an edit after it sends nothing", async () => {
    await refusedSave();
    store().keepEditing();
    expect(store()).toMatchObject({ conflictDetected: true, conflictChoiceOpen: false, dirty: true, project: MINE });

    store().updateProject({ name: "Mine, edited again" });
    store().debouncedSave();
    await vi.advanceTimersByTimeAsync(5_000);

    expect(saveProject).toHaveBeenCalledTimes(1);
    expect(store()).toMatchObject({ conflictChoiceOpen: false, savePending: false });
  });

  it("a save asked for while the edit is held sends nothing and puts the choice back", async () => {
    await refusedSave();
    store().keepEditing();

    await store().save();

    expect(saveProject).toHaveBeenCalledTimes(1);
    expect(store().conflictChoiceOpen).toBe(true);
  });

  it("Save Mine Over It sends the same edit naming the revision saved now", async () => {
    await refusedSave("a-2");
    saveProject.mockResolvedValueOnce({ status: "saved", etag: '"a-3"' });

    await store().saveMineOverIt();

    expect(saveProject).toHaveBeenCalledTimes(2);
    const [sent, ifMatch] = saveProject.mock.calls[1];
    expect(sent).toBe(MINE);
    expect(ifMatch).toBe('"a-2"');
    expect(store()).toMatchObject({
      conflictDetected: false,
      conflictChoiceOpen: false,
      conflictRevision: null,
      error: null,
      dirty: false,
      etag: '"a-3"',
      revision: "a-3",
    });
  });

  it("Save Mine Over It after Keep Editing sends what the page holds now", async () => {
    await refusedSave("a-2");
    store().keepEditing();
    store().updateProject({ name: "Mine, edited again" });
    saveProject.mockResolvedValueOnce({ status: "saved", etag: '"a-3"' });

    await store().saveMineOverIt();

    expect(saveProject.mock.calls[1][0].project.name).toBe("Mine, edited again");
    expect(store().conflictDetected).toBe(false);
  });

  it("a second refusal of Save Mine Over It puts the choice back with the newer revision", async () => {
    await refusedSave("a-2");
    saveProject.mockRejectedValueOnce(new ConflictError(SENTENCE, "a-5"));

    await store().saveMineOverIt();

    expect(saveProject.mock.calls[1][1]).toBe('"a-2"');
    expect(store()).toMatchObject({ conflictDetected: true, conflictChoiceOpen: true, conflictRevision: "a-5" });
  });

  it("Reload Theirs opens the copy saved now and clears the choice", async () => {
    await refusedSave("a-2");
    getProject.mockResolvedValueOnce({ ...THEIRS, _etag: '"a-2"' });

    await store().forceReload();

    expect(store()).toMatchObject({
      project: THEIRS,
      dirty: false,
      conflictDetected: false,
      conflictChoiceOpen: false,
      conflictRevision: null,
      etag: '"a-2"',
    });
  });
});
