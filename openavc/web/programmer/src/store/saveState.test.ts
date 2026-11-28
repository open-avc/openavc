import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { ApiError } from "../api/errors";
import type { ProjectConfig } from "../api/types";

/**
 * Saving now (Ctrl+S, the toolbar's Save, the Theme Studio before a delete),
 * driven through the real store: the save waiting on its timer goes at once
 * and alone, a direct one goes when changes are unsaved and none is waiting,
 * and the answer is whether the server now holds the project as it stands.
 */

const { saveProject } = vi.hoisted(() => ({ saveProject: vi.fn() }));

vi.mock("../api/restClient", () => ({
  saveProject,
  getProject: vi.fn(),
  ConflictError: class ConflictError extends Error {},
}));

const { useProjectStore } = await import("./projectStore");
const { saveNow } = await import("./saveState");

const PROJECT = { openavc_version: "0.13.0" } as unknown as ProjectConfig;

beforeEach(() => {
  vi.useFakeTimers();
  saveProject.mockReset();
  saveProject.mockResolvedValue({ etag: '"2"' });
  useProjectStore.setState({
    project: PROJECT, etag: '"1"', dirty: false, error: null, conflictDetected: false,
    saving: false, savePending: false, saveRetryIn: null,
  });
});

afterEach(() => {
  vi.useRealTimers();
});

/** An edit waiting on the save's timer, as every UI Builder edit does. */
function editWaitingOnTheTimer() {
  const store = useProjectStore.getState();
  store.update({ openavc_version: "0.13.1" } as Partial<ProjectConfig>);
  store.debouncedSave(2000);
}

/** Save now, and run it to its answer, past the timer and any retry's wait. */
async function savedNow(): Promise<boolean> {
  const saved = saveNow();
  await vi.advanceTimersByTimeAsync(10_000);
  return saved;
}

describe("saving now", () => {
  it("sends an edit waiting on its timer once", async () => {
    editWaitingOnTheTimer();

    const saved = await savedNow();

    expect(saveProject).toHaveBeenCalledTimes(1);
    expect(saved).toBe(true);
  });

  it("sends unsaved changes with no save waiting", async () => {
    useProjectStore.setState({ dirty: true });

    expect(await savedNow()).toBe(true);
    expect(saveProject).toHaveBeenCalledTimes(1);
  });

  it("sends nothing when the server already has the project", async () => {
    expect(await savedNow()).toBe(true);
    expect(saveProject).not.toHaveBeenCalled();
  });

  it("answers false when the server did not take it", async () => {
    saveProject.mockRejectedValue(new ApiError(400, '{"detail":"Project name is required"}'));
    editWaitingOnTheTimer();

    expect(await savedNow()).toBe(false);
  });
});
