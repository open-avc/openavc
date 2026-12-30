import { create } from "zustand";
import type { ProjectConfig } from "../api/types";
import * as api from "../api/restClient";
import { ApiError, apiErrorCode, isNoAnswerError, noAnswerCame, parseApiError } from "../api/errors";
import { newClientId } from "../api/clientId";
import { NO_CONFLICT, runSaveWithRetry, type SaveFailureKind } from "./projectStoreSave";

/**
 * The sentence a failed save shows the user, rendered across the top of the
 * app as "Save failed: <this>" (components/shared/SaveFailedBanner.tsx).
 *
 * A 401 gets its own, because it is the one failure the user has already
 * lived through by the time they read it: the fetch interceptor shows the
 * sign-in screen on the first 401, so this banner is what greets them after
 * they sign back in, and the server's "Authentication required" then reads as
 * a demand rather than an explanation. Everything else is the server's own
 * sentence, unwrapped from the `ApiError: API 500: {"detail":...}` envelope
 * that `String(e)` used to print here.
 */
export function saveFailureMessage(e: unknown): string {
  if (e instanceof ApiError && e.status === 401) {
    return "Your session had ended. The change is still here, so you can save it again.";
  }
  return parseApiError(e);
}

/**
 * Whether a failed save is tried again, from what the server answered: its
 * `code` where the answer has one (a 409 is a conflict or a refusal, by its
 * code), else its status. A change that was not applied, or a server still
 * starting, took nothing in, so the save is tried again; no answer, or a
 * gateway's or a bare 500 that does not say, is sent again as the same save
 * under its operation id (store/projectStoreSave.ts). Anything else is the
 * answer the same save would get again.
 */
export function saveFailureKind(e: unknown): SaveFailureKind {
  if (e instanceof api.ConflictError) return "conflict";
  if (isNoAnswerError(e)) return "unknown";
  if (!(e instanceof ApiError)) return "final";
  const code = apiErrorCode(e);
  if (code === "not_applied" || e.status === 503) return "not_taken";
  if (e.status >= 500 && !code) return "unknown";
  return "final";
}

interface ServerCopy {
  project: ProjectConfig;
  etag: string | null;
  revision: string | null;
}

/**
 * The project as the server holds it, for `load` and `forceReload`, or null
 * when it could not be had, with why written to `loadError` through `fail`.
 */
async function fetchServerCopy(
  fail: (patch: { loadError: string; loading: false }) => void,
): Promise<ServerCopy | null> {
  try {
    const raw = await api.getProject();
    const etag = raw._etag ?? null;
    delete raw._etag;
    // The ETag is an opaque token — compared for equality and nothing else.
    // It used to be a counter this parsed to a number; that counter restarted
    // at 0 every boot, so a tab left open across a restart held one the
    // server agreed with.
    const revision = etag ? etag.replace(/"/g, "") : null;
    return { project: raw, etag, revision };
  } catch (e) {
    fail({ loadError: parseApiError(e), loading: false });
    return null;
  }
}

/** The store once it holds the server's copy: nothing unsaved, nothing failed. */
function adopted(copy: ServerCopy, loadGeneration: number) {
  return {
    ...copy,
    loading: false,
    loadError: null,
    dirty: false,
    loadGeneration: loadGeneration + 1,
    ...NO_CONFLICT,
    saveOperation: null,
    saveSending: null,
  };
}

interface UndoEntry {
  description: string;
  snapshot: Partial<ProjectConfig>;
  /** The typing run that made the entry (`updateWithUndo`'s `run`). */
  run?: string;
}

const MAX_UNDO = 50;

/** Whether a change of `run` joins the last undo entry: it is still that
 *  run's, and holds everything the change touches. */
function continuesRun(last: UndoEntry | undefined, run: string | undefined, patch: Partial<ProjectConfig>): boolean {
  if (run === undefined || last?.run !== run) return false;
  return Object.keys(patch).every((key) => key in last.snapshot);
}

/** Whether the project can be another than the one this tab holds after this
 *  failure: no answer says what was done, or the answer is that it is newer,
 *  or that what the change was about is gone. */
function mayHaveMoved(e: unknown): boolean {
  return noAnswerCame(e) || apiErrorCode(e) === "conflict" || (e instanceof ApiError && e.status === 404);
}

/** Whether undoing any of these would write a section as it was before a
 *  change the server made to it. */
function heldBefore(entries: UndoEntry[], before: ProjectConfig | null, after: ProjectConfig | null): boolean {
  const sections = new Set(entries.flatMap((entry) => Object.keys(entry.snapshot) as (keyof ProjectConfig)[]));
  return [...sections].some((key) => JSON.stringify(before?.[key]) !== JSON.stringify(after?.[key]));
}

/** The undo histories kept beside this store's on the same project (the UI
 *  Builder's), each dropped with this store's when `forceReload` replaces the
 *  project they were made on. */
const _followingHistories = new Set<() => void>();

/** Drop `clear`'s history whenever this store drops its own on a forced
 *  reload. Called once, by the store that keeps the history. */
export function dropWithProjectUndo(clear: () => void): void {
  _followingHistories.add(clear);
}

// Module-level debounce timer for debouncedSave
let _saveTimer: ReturnType<typeof setTimeout> | undefined;

// Serializes saves so a second save() call while one is in flight doesn't
// fire a concurrent PUT with a stale ETag (which would 409). When _saveInFlight
// is set, the current save's tail will fire one more save after it completes.
// _saveChain tracks the in-flight save (and any chained re-save) so callers
// that `await save()` see completion of the actual underlying write.
let _saveInFlight = false;
let _resaveQueued = false;
let _saveChain: Promise<void> = Promise.resolve();

interface ProjectStore {
  project: ProjectConfig | null;
  loading: boolean;
  saving: boolean;
  savePending: boolean;  // true while debouncedSave timer is pending
  /** Why the last save failed, or the version conflict's sentence: the
   *  save's alone. A failed load is `loadError`, so it never reads as a
   *  failed save. */
  error: string | null;
  /** Seconds until a failed save is tried again, while one waits: a retry,
   *  said as one (store/saveState.ts), never as `error`. */
  saveRetryIn: number | null;
  /** The save out now, or the last one never answered, and what it sent
   *  (store/projectStoreSave.ts). */
  saveOperation: string | null;
  saveSending: ProjectConfig | null;
  /** Why the last project load failed, until a load gets the project. */
  loadError: string | null;
  dirty: boolean;
  revision: string | null;  // kept for WebSocket project.reloaded detection
  loadGeneration: number;  // invalidates project resources after an accepted load
  etag: string | null;  // ETag for optimistic concurrency
  /** A save was refused because the project changed on the system since
   *  this page loaded it: the edit waits for the person's choice, and no
   *  save goes out on its own until it is made (each would be refused the
   *  same way). Reload Theirs, a save that lands, or a load clears it. */
  conflictDetected: boolean;
  /** The revision the refusal named as saved now, which Save Mine Over It
   *  names in its save. */
  conflictRevision: string | null;
  /** The choice is on screen. Keep Editing closes it; a save asked for while
   *  the edit waits puts it back. */
  conflictChoiceOpen: boolean;

  // Undo/redo
  undoStack: UndoEntry[];
  redoStack: UndoEntry[];
  lastUndoDescription: string;

  /** Refetch the project from the server. Resolves true only when the
   *  store's project was actually replaced — false when the fetch was
   *  skipped or discarded because local unsaved changes exist. */
  load: () => Promise<boolean>;
  /** The failed-load line's Retry: saves unsaved edits first (a load skips
   *  while they exist, and dropping them is never a retry's to do), then
   *  loads. A save that fails or conflicts leaves its own line and no load. */
  retryLoad: () => Promise<void>;
  save: (retryCount?: number) => Promise<void>;
  /** Settles once the save under way, and any it chains, is done. */
  whenSaved: () => Promise<void>;
  /** A change the server makes to the saved project for this tab (a
   *  collection added). It takes its turn as a save does: after the one under
   *  way, with any asked for meanwhile waiting for it, and the notice of it
   *  read as this tab's own. `change` gets the revision to name; when it is
   *  done the store takes in the project it left, and drops this store's undo
   *  history where undoing would write a section back over it. The same
   *  follows a failure the project can have changed behind (`mayHaveMoved`). Unsaved edits are the
   *  caller's to save first (`saveNow`). */
  changeOnServer: <T>(change: (etag: string | null) => Promise<T>) => Promise<T>;
  debouncedSave: (delay?: number) => void;
  flushSave: () => void;
  update: (patch: Partial<ProjectConfig>) => void;
  /** A change Undo takes back. With `run`, a change that comes while the
   *  last entry is still that run's, and touches only what that entry holds,
   *  joins it instead of making one of its own: typing in a field passes one
   *  run for the visit to the field, so the visit is one step, and Undo puts
   *  back what was there before the first keystroke. */
  updateWithUndo: (patch: Partial<ProjectConfig>, description: string, run?: string) => void;
  updateProject: (patch: Partial<ProjectConfig["project"]>) => void;
  setProject: (project: ProjectConfig) => void;
  /** Send the edit again over the project saved now, naming the revision
   *  the refusal answered with. */
  saveMineOverIt: () => Promise<void>;
  /** Close the choice and keep the edit, unsaved. */
  keepEditing: () => void;
  /** Replace the project with the server's, unsaved edits and all, and drop
   *  every undo history kept on it (this store's and those following it,
   *  `dropWithProjectUndo`). A fetch that fails changes neither. */
  forceReload: () => Promise<void>;
  undo: () => void;
  redo: () => void;
}

export const useProjectStore = create<ProjectStore>((set, get) => ({
  project: null,
  loading: false,
  saving: false,
  savePending: false,
  error: null,
  saveRetryIn: null,
  saveOperation: null,
  saveSending: null,
  loadError: null,
  dirty: false,
  revision: null,
  loadGeneration: 0,
  etag: null,
  ...NO_CONFLICT,

  undoStack: [],
  redoStack: [],
  lastUndoDescription: "",

  load: async () => {
    // Skip reload if we have local unsaved changes (prevents save/reload race)
    if (get().dirty) return false;
    set({ loading: true, error: null });
    const copy = await fetchServerCopy(set);
    if (!copy) return false;
    if (get().dirty) {
      set({ loading: false });
      return false;
    }
    set(adopted(copy, get().loadGeneration));
    return true;
  },

  retryLoad: async () => {
    if (get().dirty) await get().save();
    await get().load();
  },

  save: async (retryCount = 0): Promise<void> => {
    // Don't stack concurrent saves — they'd send the same stale ETag and 409.
    // Mark that another save is wanted and return the chain promise so callers
    // that `await save()` (e.g. the import flow) wait for the actual write.
    if (_saveInFlight) {
      _resaveQueued = true;
      await _saveChain;
      return;
    }
    if (!get().project) return;
    if (get().conflictDetected) {
      // Sent now, it would be refused again: the choice comes back instead.
      set({ conflictChoiceOpen: true });
      return;
    }

    const performSave = async (): Promise<void> => {
      if (!get().project) return;
      _saveInFlight = true;
      // Retries are awaited inside runSaveWithRetry, so this promise (and thus
      // _saveChain) resolves only after the final underlying write — see
      // projectStoreSave.ts.
      const outcome = await runSaveWithRetry(
        {
          getProject: () => get().project,
          getEtag: () => get().etag,
          getGeneration: () => get().loadGeneration,
          newOperationId: newClientId,
          saveProject: (project, etag, operation) => api.saveProject(project, etag, "edit", operation),
          classify: saveFailureKind,
          conflictMessage: (e) => (e as Error).message,
          conflictRevision: (e) => (e instanceof api.ConflictError ? e.revision : null),
          failureMessage: saveFailureMessage,
          setState: (patch) => set(patch),
          sleep: (ms) => new Promise<void>((resolve) => setTimeout(resolve, ms)),
        },
        retryCount,
      );
      if (outcome === "conflict") {
        _saveInFlight = false;
        _resaveQueued = false;  // the edit waits for the person's choice
        return;
      }
      _saveInFlight = false;
      // Chain another save only when there's genuinely more to write: the user
      // kept editing during a SUCCESSFUL save (dirty carries editedDuringSave),
      // or a save was queued while we were busy. A failed save also leaves
      // dirty=true, but re-chaining on that would spin forever, so gate on
      // "saved".
      if (_resaveQueued || (outcome === "saved" && get().dirty)) {
        _resaveQueued = false;
        await get().save();
      }
    };

    _saveChain = performSave();
    return _saveChain;
  },

  whenSaved: () => _saveChain,

  changeOnServer: async (change) => {
    while (_saveInFlight) await _saveChain;
    _saveInFlight = true;
    set({ saving: true });
    const work = (async () => {
      const before = get().project;
      const takeIn = async () => {
        await get().load();
        const { project, undoStack, redoStack } = get();
        if (heldBefore([...undoStack, ...redoStack], before, project)) set({ undoStack: [], redoStack: [] });
      };
      try {
        const answer = await change(get().etag);
        await takeIn();
        return answer;
      } catch (e) {
        if (mayHaveMoved(e)) await takeIn();
        throw e;
      }
    })().finally(() => {
      _saveInFlight = false;
      set({ saving: false });
    });
    _saveChain = work.then(() => undefined, () => undefined);
    try {
      return await work;
    } finally {
      // A save asked for meanwhile goes now. It meets the server's check on
      // the revision, which is what asks the person when it held an edit.
      if (_resaveQueued) {
        _resaveQueued = false;
        if (get().dirty) await get().save();
      }
    }
  },

  debouncedSave: (delay = 500) => {
    clearTimeout(_saveTimer);
    // An edit made while a refused save waits for its choice stays unsaved:
    // nothing goes out on its own until the choice is made.
    if (get().conflictDetected) {
      _saveTimer = undefined;
      set({ savePending: false });
      return;
    }
    set({ savePending: true });
    _saveTimer = setTimeout(() => {
      _saveTimer = undefined;
      if (get().conflictDetected) set({ savePending: false });
      else get().save();
    }, delay);
  },

  flushSave: () => {
    if (_saveTimer) {
      clearTimeout(_saveTimer);
      _saveTimer = undefined;
      get().save();
    }
  },

  update: (patch) => {
    const { project } = get();
    if (!project) return;
    set({ project: { ...project, ...patch }, dirty: true });
  },

  updateWithUndo: (patch, description, run) => {
    const { project, undoStack } = get();
    if (!project) return;

    if (continuesRun(undoStack[undoStack.length - 1], run, patch)) {
      set({ project: { ...project, ...patch }, dirty: true, redoStack: [], lastUndoDescription: "" });
      return;
    }

    // Snapshot only the keys being changed
    const snapshot: Partial<ProjectConfig> = {};
    for (const key of Object.keys(patch) as (keyof ProjectConfig)[]) {
      (snapshot as Record<string, unknown>)[key] = project[key];
    }

    set({
      project: { ...project, ...patch },
      dirty: true,
      undoStack: [...undoStack.slice(-(MAX_UNDO - 1)), { description, snapshot, run }],
      redoStack: [],
      lastUndoDescription: "",
    });
  },

  updateProject: (patch) => {
    const { project } = get();
    if (!project) return;
    set({
      project: { ...project, project: { ...project.project, ...patch } },
      dirty: true,
    });
  },

  setProject: (project) => set({ project, dirty: false }),

  saveMineOverIt: async () => {
    const { conflictDetected, conflictRevision } = get();
    if (!conflictDetected) return;
    // The save is made on the revision saved now, so it is held to that one:
    // a save landed after the refusal is refused again, with its own revision.
    set({
      ...NO_CONFLICT,
      error: null,
      etag: conflictRevision === null ? null : `"${conflictRevision}"`,
      revision: conflictRevision,
    });
    await get().save();
  },

  keepEditing: () => set({ conflictChoiceOpen: false }),

  forceReload: async () => {
    set({ loading: true, error: null, dirty: false, ...NO_CONFLICT });
    const copy = await fetchServerCopy(set);
    if (!copy) return;
    set({ ...adopted(copy, get().loadGeneration), undoStack: [], redoStack: [] });
    for (const clear of _followingHistories) clear();
  },

  undo: () => {
    const { project, undoStack, redoStack } = get();
    if (!project || undoStack.length === 0) return;

    const entry = undoStack[undoStack.length - 1];

    // Snapshot current state for redo
    const redoSnapshot: Partial<ProjectConfig> = {};
    for (const key of Object.keys(entry.snapshot) as (keyof ProjectConfig)[]) {
      (redoSnapshot as Record<string, unknown>)[key] = project[key];
    }

    set({
      project: { ...project, ...entry.snapshot },
      dirty: true,
      undoStack: undoStack.slice(0, -1),
      redoStack: [...redoStack, { description: entry.description, snapshot: redoSnapshot }],
      lastUndoDescription: `Undo: ${entry.description}`,
    });

    // Auto-save after undo
    get().debouncedSave(100);
  },

  redo: () => {
    const { project, undoStack, redoStack } = get();
    if (!project || redoStack.length === 0) return;

    const entry = redoStack[redoStack.length - 1];

    // Snapshot current state for undo
    const undoSnapshot: Partial<ProjectConfig> = {};
    for (const key of Object.keys(entry.snapshot) as (keyof ProjectConfig)[]) {
      (undoSnapshot as Record<string, unknown>)[key] = project[key];
    }

    set({
      project: { ...project, ...entry.snapshot },
      dirty: true,
      undoStack: [...undoStack, { description: entry.description, snapshot: undoSnapshot }],
      redoStack: redoStack.slice(0, -1),
      lastUndoDescription: `Redo: ${entry.description}`,
    });

    // Auto-save after redo
    get().debouncedSave(100);
  },
}));

/**
 * Re-sync the store after a dedicated device endpoint (PUT /devices/{id})
 * persisted a config change server-side. That endpoint bumps the project
 * revision, so the store's cached ETag is stale from this point on.
 *
 * Clean store: refetch the project so both the content and the ETag match the
 * server again. Store with unsaved edits (or a save in flight): a refetch
 * would clobber them, so mirror just the persisted config into the in-memory
 * project instead — the stale ETag is covered by the server's 409 guard on
 * the next full-project save.
 *
 * Never after a login was saved: the config it mirrors is the one this tab
 * sent, typed login and all. syncDeviceFromServer mirrors the server's copy,
 * which holds the "saved on this system" marker instead.
 */
export async function syncDeviceConfig(
  deviceId: string,
  config: Record<string, unknown>,
): Promise<void> {
  const store = useProjectStore.getState();
  if (store.dirty || store.saving) {
    const cur = store.project;
    if (cur) {
      store.update({
        devices: cur.devices.map((d) =>
          d.id === deviceId ? { ...d, config } : d,
        ),
      });
    }
    return;
  }
  await store.load();
}

/**
 * Re-sync the store after a device's setup wizard finished, whether it worked
 * or not (a wizard can save new settings before a later step fails).
 *
 * The wizard writes the device's settings on the server from a run this tab
 * started, so the project.reloaded that follows names this tab and the
 * WebSocket handler leaves the refetch to the caller (hooks/projectReload.ts).
 * Nothing else hands this tab the new project, so without this its ETag stayed
 * behind the server's and its next save was refused as another session's.
 *
 * Clean store: refetch. Store with unsaved edits (or a save in flight): a
 * refetch would clobber them, so mirror just this device's persisted config
 * and connection, as syncDeviceConfig does, and the next full-project save
 * meets the server's 409 guard.
 */
export async function syncAfterSetupAction(deviceId: string): Promise<void> {
  await syncDeviceFromServer(deviceId);
}

/**
 * Re-sync the store with the server's copy of one device after this tab wrote
 * its settings on the server: a refetch when the store is clean, else that
 * device's persisted config and connection mirrored in, as
 * syncAfterSetupAction describes. What lands in the store is what the server
 * saved, so a login entered goes back as the "saved on this system" marker,
 * never as the value typed.
 */
export async function syncDeviceFromServer(deviceId: string): Promise<void> {
  const store = useProjectStore.getState();
  if (!store.dirty && !store.saving) {
    await store.load();
    return;
  }
  let server: ProjectConfig;
  try {
    server = await api.getProject();
  } catch {
    return;
  }
  const saved = server.devices.find((d) => d.id === deviceId);
  const cur = useProjectStore.getState().project;
  if (!saved || !cur) return;
  const connections = { ...cur.connections };
  const connection = server.connections?.[deviceId];
  if (connection) connections[deviceId] = connection;
  else delete connections[deviceId];
  useProjectStore.getState().update({
    devices: cur.devices.map((d) =>
      d.id === deviceId ? { ...d, config: saved.config } : d,
    ),
    connections,
  });
}
