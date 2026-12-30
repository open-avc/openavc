import { describe, it, expect, vi, beforeEach } from "vitest";
import type { ProjectConfig } from "../api/types";

// A change the server makes to the saved project for this tab (a collection
// added): it takes its turn among the saves, names the revision this tab has,
// and leaves this tab on the project it made, with no undo entry that would
// write a section back over it.

const { saveProject, getProject } = vi.hoisted(() => ({ saveProject: vi.fn(), getProject: vi.fn() }));
vi.mock("../api/restClient", () => ({ saveProject, getProject, ConflictError: class ConflictError extends Error {} }));

import { ApiError } from "../api/errors";
import { useProjectStore } from "./projectStore";

const store = () => useProjectStore.getState();
const project = (over: Record<string, unknown> = {}) =>
  ({ openavc_version: "0.19.0", macros: [], variables: [], ui: { pages: [] }, ...over }) as unknown as ProjectConfig;
const WITH_MACRO = { macros: [{ id: "start", name: "Start", steps: [] }] };

/** A promise the test settles when it chooses. */
function held<T>() {
  let settle!: (value: T) => void;
  const promise = new Promise<T>((resolve) => { settle = resolve; });
  return { promise, settle };
}

beforeEach(() => {
  saveProject.mockReset().mockResolvedValue({ etag: '"r2"' });
  getProject.mockReset().mockResolvedValue({ ...project(WITH_MACRO), _etag: '"r3"' });
  useProjectStore.setState({
    project: project(), etag: '"r1"', revision: "r1", dirty: false, saving: false, savePending: false, error: null,
    conflictDetected: false, undoStack: [], redoStack: [],
  } as never);
});

describe("a change the server makes for this tab", () => {
  it("answers what the server did and takes in the project it left", async () => {
    const change = vi.fn().mockResolvedValue("done");
    expect(await store().changeOnServer(change)).toBe("done");
    expect(change).toHaveBeenCalledExactlyOnceWith('"r1"');
    expect(store()).toMatchObject({ etag: '"r3"', saving: false, dirty: false, project: project(WITH_MACRO) });
  });

  it("waits for the save under way, and names the revision that save made", async () => {
    const saving = held<{ etag: string }>();
    saveProject.mockReturnValueOnce(saving.promise);
    useProjectStore.setState({ dirty: true });
    const save = store().save();
    const change = vi.fn().mockResolvedValue(null);
    const changed = store().changeOnServer(change);
    await Promise.resolve();
    expect(change).not.toHaveBeenCalled();
    saving.settle({ etag: '"r2"' });
    await Promise.all([save, changed]);
    expect(change).toHaveBeenCalledExactlyOnceWith('"r2"');
  });

  it("holds a save asked for meanwhile until it is done, then sends it with the edit", async () => {
    const working = held<null>();
    const changed = store().changeOnServer(() => working.promise);
    store().update({ variables: [{ id: "v" }] } as never);
    const save = store().save();
    await Promise.resolve();
    expect(saveProject).not.toHaveBeenCalled();
    working.settle(null);
    await Promise.all([changed, save]);
    expect(saveProject).toHaveBeenCalledOnce();
    expect(saveProject.mock.calls[0][0]).toMatchObject({ variables: [{ id: "v" }] });
  });

  it("passes a refusal on and leaves the project, and saves work after it", async () => {
    const refusal = new Error("no");
    await expect(store().changeOnServer(() => Promise.reject(refusal))).rejects.toBe(refusal);
    expect(store()).toMatchObject({ project: project(), etag: '"r1"', saving: false });
    useProjectStore.setState({ dirty: true });
    await store().save();
    expect(saveProject).toHaveBeenCalledOnce();
  });

  it.each([
    ["no answer came", new TypeError("Failed to fetch")],
    ["a gateway answered", new ApiError(502, "Bad Gateway")],
    ["the project was newer", new ApiError(409, '{"code": "conflict"}')],
    ["what it was about was gone", new ApiError(404, "{}")],
  ])("reads the project again when %s, since it can have changed", async (_what, failure) => {
    await expect(store().changeOnServer(() => Promise.reject(failure))).rejects.toBe(failure);
    expect(store()).toMatchObject({ project: project(WITH_MACRO), etag: '"r3"', saving: false });
  });

  it.each([
    ["drops", { macros: [] }, 0],
    ["keeps", { variables: [] }, 1],
  ])("%s undo entries by whether they hold a section it changed", async (_word, snapshot, left) => {
    useProjectStore.setState({ undoStack: [{ description: "Edit", snapshot }] } as never);
    await store().changeOnServer(async () => null);
    expect(store().undoStack).toHaveLength(left);
  });
});
