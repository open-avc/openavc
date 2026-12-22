import type {
  LoginsWaiting,
  ProjectConfig,
  LibraryProject,
  LibraryProjectDetail,
} from "./types";
import { BASE, request } from "./base";
import { ApiError } from "./errors";
import { OPERATION_HEADER } from "./clientId";
import { loginsWaitingIn } from "./loginsWaiting";


// --- Project ---

// Serialized project size from the most recent GET/PUT, so the save path can
// decide up front whether to stringify in a worker (same >512 KB threshold as
// the read path) without first paying for a main-thread stringify to find out.
let lastProjectTextSize = 0;

/** Stringify the project for a PUT, in a worker when it's known to be large. */
async function stringifyProject(project: ProjectConfig): Promise<string> {
  let text: string | null = null;
  if (lastProjectTextSize > 512_000 && typeof Worker !== "undefined") {
    text = await new Promise<string | null>((resolve) => {
      let worker: Worker;
      try {
        worker = new Worker(
          new URL("../workers/projectSerializer.ts", import.meta.url),
          { type: "module" }
        );
      } catch {
        resolve(null);
        return;
      }
      worker.onmessage = (e) => {
        worker.terminate();
        resolve(e.data.ok ? e.data.text : null);
      };
      worker.onerror = () => {
        worker.terminate();
        resolve(null);
      };
      try {
        worker.postMessage(project);
      } catch {
        // Structured clone failed — fall back to the main thread.
        worker.terminate();
        resolve(null);
      }
    });
  }
  if (text === null) text = JSON.stringify(project);
  lastProjectTextSize = text.length;
  return text;
}

export async function getProject(): Promise<ProjectConfig & { _etag?: string }> {
  const res = await fetch(`${BASE}/project`, {
    headers: { "Content-Type": "application/json" },
  });
  if (!res.ok) {
    const body = await res.text();
    throw new ApiError(res.status, body);
  }
  const etag = res.headers.get("etag") ?? undefined;
  const text = await res.text();
  lastProjectTextSize = text.length;

  let data: ProjectConfig;
  if (text.length > 512_000 && typeof Worker !== "undefined") {
    data = await new Promise<ProjectConfig>((resolve, reject) => {
      const worker = new Worker(
        new URL("../workers/projectParser.ts", import.meta.url),
        { type: "module" }
      );
      worker.onmessage = (e) => {
        worker.terminate();
        if (e.data.ok) resolve(e.data.data);
        else reject(new Error(e.data.error));
      };
      worker.onerror = () => {
        worker.terminate();
        // Fall back to a main-thread parse, but a malformed body would throw
        // here and, inside this handler, escape without settling the promise —
        // leaving getProject() (and the IDE's load) hung forever. Reject so the
        // failure surfaces instead, matching the non-worker branch below.
        try {
          resolve(JSON.parse(text));
        } catch (err) {
          reject(err instanceof Error ? err : new Error(String(err)));
        }
      };
      worker.postMessage(text);
    });
  } else {
    data = JSON.parse(text);
  }

  if (etag) (data as any)._etag = etag;
  return data;
}

export async function getSystemStatus(): Promise<Record<string, unknown>> {
  return request("/status");
}

/** A save refused because the project moved past the revision it was made
 *  on. `revision` is the one the server holds now, which the same save sent
 *  again names to be saved over it; null when the answer names none. */
export class ConflictError extends Error {
  readonly revision: string | null;

  constructor(message: string, revision: string | null = null) {
    super(message);
    this.name = "ConflictError";
    this.revision = revision;
  }
}

/** An error answer's JSON body, or nothing when it has none. */
function answerFields(body: string): { detail?: unknown; code?: unknown; revision?: unknown } {
  try {
    const fields: unknown = JSON.parse(body);
    return fields && typeof fields === "object" ? fields : {};
  } catch {
    return {};
  }
}

/** What a project save answers. An import (`mode` "import") also names the
 *  devices and plugins that wait for their login, and what became of the
 *  files beside the project it replaced: `previous_files` is "kept" when it
 *  was the same project and "set_aside" (in the backup the import took) when
 *  it was another, with the server's sentence for it in `notice`. */
export interface ProjectSaveAnswer extends LoginsWaiting {
  status: string;
  etag?: string;
  previous_files?: "kept" | "set_aside";
  notice?: string;
}

/**
 * PUT the whole project. `operation` names this save: sent again under the
 * same id after its answer was lost, it is answered with what it did. A 409
 * is a `ConflictError` when another writer moved the project, and an
 * `ApiError` when the server refused the change itself (`code` "refused"),
 * which reloading would not fix.
 */
export async function saveProject(
  project: ProjectConfig,
  etag?: string,
  mode: "edit" | "import" = "edit",
  operation?: string,
): Promise<ProjectSaveAnswer> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (etag) headers["If-Match"] = etag;
  if (operation) headers[OPERATION_HEADER] = operation;

  const suffix = mode === "import" ? "?mode=import" : "";
  const res = await fetch(`${BASE}/project${suffix}`, {
    method: "PUT",
    headers,
    body: await stringifyProject(project),
  });

  if (res.status === 409) {
    const body = await res.text();
    const { detail, code, revision } = answerFields(body);
    if (code === "refused") throw new ApiError(res.status, body);
    // Prefer the server's sentence: only it knows whether another writer
    // landed a save or this page's ETag is from before a restart.
    throw new ConflictError(
      (typeof detail === "string" && detail) ||
        "Project was modified by another session. Reload to see the latest changes.",
      typeof revision === "string" ? revision : null,
    );
  }
  if (!res.ok) {
    const body = await res.text();
    throw new ApiError(res.status, body);
  }

  const result = await res.json();
  const answer: ProjectSaveAnswer = { status: result.status, etag: res.headers.get("etag") ?? undefined };
  // An import also names the devices and plugins that wait for their login,
  // and what became of the files beside the project it replaced.
  if (Array.isArray(result.needs_login)) Object.assign(answer, loginsWaitingIn(result));
  if (result.previous_files === "kept" || result.previous_files === "set_aside") {
    answer.previous_files = result.previous_files;
  }
  if (typeof result.notice === "string" && result.notice) answer.notice = result.notice;
  return answer;
}

/** Save a secret command parameter (a stream key in a macro step or a
 *  control's action) on this system. Resolves the marker the step holds in
 *  its place; the value is never read back (components/shared/savedParams.ts). */
export async function saveParamValue(value: string): Promise<string> {
  const answer = await request<{ marker: string }>("/saved-params", {
    method: "POST",
    body: JSON.stringify({ value }),
  });
  return answer.marker;
}

/** Whether a value is saved on this system under a saved parameter's name. */
export async function savedParamState(name: string): Promise<boolean> {
  const answer = await request<{ saved: boolean }>(`/saved-params/${encodeURIComponent(name)}`);
  return answer.saved;
}

export async function reloadProject(): Promise<{ status: string }> {
  return request("/project/reload", { method: "POST" });
}

/** Clear the notice a startup recovery left. The record survives restarts
 *  until this is called, so dismissing is the acknowledgement it was read. */
export async function dismissRecoveryNotice(): Promise<{ status: string; cleared: boolean }> {
  return request("/project/recovery/dismiss", { method: "POST" });
}

/** One thing loading the running project changed in it, or found and left
 *  for Validate, when an earlier release saved it. `location` is in the words
 *  Validate's report uses. */
export interface UpdateNote {
  kind: "changed" | "found";
  message: string;
  location: string;
  page_id: string;
  element_id: string;
}

/** What loading the running project changed in it; `notes` is empty when
 *  there is nothing to say. */
export async function getUpdateNotice(): Promise<{ at: string; notes: UpdateNote[] }> {
  return request("/project/update-notice");
}

/** Clear that notice. It stays through restarts until this is called. */
export async function dismissUpdateNotice(): Promise<{ status: string; cleared: boolean }> {
  return request("/project/update-notice/dismiss", { method: "POST" });
}

// --- Backups ---

export interface BackupInfo {
  filename: string;
  reason: string;
  timestamp: string;
  project_name: string;
  size: number;
  format: "zip" | "legacy";
}

export async function listBackups(): Promise<BackupInfo[]> {
  return (await request<{ backups: BackupInfo[] }>("/backups")).backups;
}

export async function createBackup(
  reason?: string
): Promise<{ status: string; filename: string }> {
  return request("/backups/create", {
    method: "POST",
    body: JSON.stringify({ reason: reason || "Manual backup" }),
  });
}

export async function restoreBackup(
  filename: string
): Promise<{ status: string; filename: string } & LoginsWaiting> {
  return request(`/backups/${encodeURIComponent(filename)}/restore`, { method: "POST" });
}

// --- The AI Assistant's Undo ---

/** A copy of the project the system keeps for the assistant's Undo. */
export interface UndoPoint {
  id: string;
}

/** Keep a copy of the project as it is now, its files included, for the AI
 *  Assistant's Undo. */
export async function createUndoPoint(): Promise<UndoPoint> {
  return request("/project/undo-points", { method: "POST" });
}

/** Take the project back to a copy `createUndoPoint` kept. `etag` is the
 *  revision it is made against: refused when the project has moved on. */
export async function restoreUndoPoint(point: UndoPoint, etag?: string): Promise<void> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (etag) headers["If-Match"] = etag;
  await request(`/project/undo-points/${encodeURIComponent(point.id)}/restore`, { method: "POST", headers });
}

// --- Project Library ---

export async function listLibrary(): Promise<LibraryProject[]> {
  return (await request<{ projects: LibraryProject[] }>("/library")).projects;
}

export async function getLibraryProject(id: string): Promise<LibraryProjectDetail> {
  return request(`/library/${id}`);
}

export async function saveToLibrary(data: {
  id: string;
  name: string;
  description?: string;
}): Promise<{ status: string; project_id: string }> {
  return request("/library", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

/** Overwrite a saved project with the running one, keeping its id and the
 *  date it was first saved. */
export async function replaceInLibrary(
  id: string,
  data: { name: string; description?: string }
): Promise<{ status: string; project_id: string }> {
  return request(`/library/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function deleteLibraryProject(
  id: string
): Promise<{ status: string; project_id: string }> {
  return request(`/library/${id}`, { method: "DELETE" });
}

export async function updateLibraryProject(
  id: string,
  data: { name?: string; description?: string }
): Promise<{ status: string; project_id: string }> {
  return request(`/library/${id}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

export async function duplicateLibraryProject(
  id: string,
  newId: string,
  newName: string
): Promise<{ status: string; project_id: string }> {
  return request(`/library/${id}/duplicate`, {
    method: "POST",
    body: JSON.stringify({ new_id: newId, new_name: newName }),
  });
}

/** Download a bundle response to the user's disk, named by the server. With
 *  a passphrase, the bundle also holds the device logins sealed with it: the
 *  passphrase goes in a POST body, never in the URL. */
async function downloadBundle(path: string, fallbackName: string, passphrase?: string): Promise<void> {
  const res = passphrase === undefined
    ? await fetch(`${BASE}${path}`)
    : await fetch(`${BASE}${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passphrase }),
      });
  if (!res.ok) throw new ApiError(res.status, await res.text());
  const disposition = res.headers.get("content-disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : fallbackName;
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export async function exportLibraryProject(id: string, loginsPassphrase?: string): Promise<void> {
  return downloadBundle(`/library/${id}/export`, `${id}.zip`, loginsPassphrase);
}

/**
 * Download the current project as a complete .zip bundle.
 *
 * Built on the server from what is on disk, so the caller saves first. It used
 * to be a client-side JSON.stringify of the store, which quietly shipped a
 * project with none of its drivers, plugins or custom controls.
 */
export async function exportCurrentProject(loginsPassphrase?: string): Promise<void> {
  return downloadBundle("/project/export", "project.zip", loginsPassphrase);
}

/** Open the sealed device logins an import of library copy `id` brought
 *  (its answer's `sealed_logins`) and keep them for that copy. A wrong
 *  passphrase is an ApiError (422) the import's prompt shows. */
export async function addImportedLogins(
  id: string,
  passphrase: string,
): Promise<{ status: string; devices: number }> {
  return request(`/library/${encodeURIComponent(id)}/logins`, {
    method: "POST",
    body: JSON.stringify({ passphrase }),
  });
}

/** Leave out the sealed device logins an import of library copy `id` brought. */
export async function skipImportedLogins(id: string): Promise<{ status: string }> {
  return request(`/library/${encodeURIComponent(id)}/logins`, { method: "DELETE" });
}

export async function importToLibrary(file: File, id?: string): Promise<{
  status: string; project_id: string;
  installed_drivers?: string[];
  missing_drivers?: { driver_id: string; driver_name: string; affected_devices: string[] }[];
  installed_plugins?: string[];
  missing_plugins?: { plugin_id: string; plugin_name: string }[];
  warnings?: string[];
  /** The export holds device logins sealed with a passphrase, waiting for
   *  addImportedLogins or skipImportedLogins. */
  sealed_logins?: { sealed_at: string };
}> {
  const formData = new FormData();
  formData.append("file", file);
  if (id) formData.append("id", id);
  const res = await fetch(`${BASE}/library/import`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) {
    const body = await res.text();
    throw new ApiError(res.status, body);
  }
  return res.json();
}

export async function openFromLibrary(
  libraryId: string,
  projectName: string,
  projectId?: string
): Promise<LoginsWaiting & {
  status: string; project_name: string;
  /** What a copy saved with its own drivers and plugins (a starter) installed
   *  as it opened, and why each it left out was refused. */
  installed_drivers?: string[];
  installed_plugins?: string[];
  warnings?: string[];
}> {
  return request("/project/open-from-library", {
    method: "POST",
    body: JSON.stringify({
      library_id: libraryId,
      project_name: projectName,
      project_id: projectId,
    }),
  });
}

export async function createBlankProject(
  projectName: string,
  projectId?: string
): Promise<{ status: string; project_name: string }> {
  return request("/project/create-blank", {
    method: "POST",
    body: JSON.stringify({
      project_name: projectName,
      project_id: projectId,
    }),
  });
}

// --- Driver Validation ---

export async function validateDrivers(): Promise<{
  available: string[];
  missing: { driver_id: string; affected_devices: string[] }[];
}> {
  return request("/project/validate-drivers");
}

// --- Plugin Validation ---

export async function validatePlugins(): Promise<{
  available: { plugin_id: string; plugin_name: string; version: string; status: string }[];
  missing: { plugin_id: string; affected_config: boolean }[];
  platform_warnings: { plugin_id: string; current_platform: string; supported_platforms: string[]; message: string }[];
}> {
  return request("/project/validate-plugins");
}
