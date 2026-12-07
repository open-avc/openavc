import type { StateHistoryEntry, ScriptReference } from "./types";
import { request } from "./base";

/**
 * Has anything reported this state key?
 *
 * `undefined` is a key the snapshot does not carry; `null` is a key a driver
 * declares and the device has not reported yet -- which is the normal state of
 * every reading on a device that has not come up. Neither is a value, and
 * printing either one puts the word "undefined" or "null" in front of somebody
 * mid-build. The panel's answer to the same question is "--"; in the IDE the
 * indicator simply does not draw.
 */
export function hasReading(value: unknown): boolean {
  return value !== undefined && value !== null;
}

// --- State ---

export async function getState(): Promise<Record<string, unknown>> {
  return (await request<{ state: Record<string, unknown> }>("/state")).state;
}

export async function getStateHistory(
  count = 50,
  prefix?: string,
): Promise<StateHistoryEntry[]> {
  const narrow = prefix ? `&prefix=${encodeURIComponent(prefix)}` : "";
  return (
    await request<{ history: StateHistoryEntry[] }>(`/state/history?count=${count}${narrow}`)
  ).history;
}

/** Set a state value. `warning`, when a `ui.` key changes nothing on a panel,
 *  names the control the project does not have or the properties the panel
 *  draws on it; the value is stored either way. */
export async function setStateValue(
  key: string,
  value: unknown
): Promise<{ key: string; value: unknown; warning?: string }> {
  return request(`/state/${key}`, {
    method: "PUT",
    body: JSON.stringify({ value }),
  });
}

// --- Macros ---

/** How a run asked for by hand ended: `status` is `completed`, `failed`,
 *  `cancelled`, `skipped` or `running`, and a `skipped` run carries `code` and
 *  `message`, the server's reason (its reason table's code and sentence). */
export interface RunAnswer {
  status: string;
  code?: string;
  message?: string;
}

/** Run a macro and say how the run ended (`RunAnswer`): `skipped` carries
 *  the server's `code` and `message`. A second run within two seconds is the
 *  server's to refuse (a 429). */
export async function executeMacro(
  macroId: string
): Promise<RunAnswer & { macro_id: string }> {
  return request(`/macros/${macroId}/execute`, { method: "POST" });
}

export async function cancelMacro(
  macroId: string
): Promise<{ status: string; macro_id: string }> {
  return request(`/macros/${macroId}/cancel`, { method: "POST" });
}

/** How a Fire now went (`RunAnswer`), and `fired_with`: the server's
 *  sentence on what the macro was handed as `$trigger.*`, which is what the
 *  trigger can supply with no real change or event. */
export interface FireNowAnswer extends RunAnswer {
  trigger_id: string;
  fired_with?: string;
}

export async function testTrigger(triggerId: string): Promise<FireNowAnswer> {
  return request(`/triggers/${triggerId}/test`, { method: "POST" });
}

/** A trigger as the RUNTIME sees it, which the project file cannot say.
 *
 *  `last_fired` is when it last started its macro, so it is `last_outcome`
 *  that separates a trigger doing its job from one that has been erroring
 *  every night. `last_reason` is why a skipped last run did not go ahead, and
 *  `last_run_at` when that record was written; an older server sends
 *  neither. */
export interface TriggerStatus {
  id: string;
  type: string;
  enabled: boolean;
  macro_id: string;
  macro_name: string;
  last_fired: number | null;
  last_outcome: "completed" | "failed" | "cancelled" | "skipped" | "error" | null;
  last_error: string | null;
  last_reason?: { code: string; message: string } | null;
  last_run_at?: number | null;
}

export async function listTriggers(): Promise<{ triggers: TriggerStatus[] }> {
  return request("/triggers");
}

/** One problem the platform found with a macro, placed where the editor draws it.
 *
 *  `scope` is the list it belongs to and `index` its row in that list, so a
 *  problem inside a conditional's branch marks the conditional -- the row
 *  somebody has to open. `path` is the full location for the sentence itself. */
export interface MacroIssue {
  scope: "step" | "trigger";
  index: number;
  path: string;
  message: string;
  /** The step's action or the trigger's type, where it is known. */
  action?: string;
  /** On a finding that a field is not filled in: which one (`device`,
   *  `condition.key`, `state_key`...), or `param` for a command parameter. */
  missing?: string;
  /** The parameter's key, when `missing` is `param`. */
  param?: string;
  /** What the step's form calls that parameter, when its driver is loaded. */
  param_label?: string;
  /** Why the runtime refuses the step outright: `file`, `platform_event`,
   *  `platform_key` or `value`. */
  refused?: string;
  /** On a trigger that never fires because a trigger loaded after it has its
   *  id: the one kept in its place, its `index` and, when it is in another
   *  macro, that macro's id (`macro`). The editor fills in `macro_name`. */
  same_id_as?: { index: number; macro?: string; macro_name?: string };
  /** A warning, not a step that won't run: a Set Variable step on a
   *  device's key, which runs and lasts until the device's next report, or on
   *  a `ui.` key that changes nothing on a panel (no such control, or a
   *  property the panel does not draw on it). */
  warning?: boolean;
}

/**
 * Ask the platform what is incomplete about these macros, without saving them.
 *
 * The rules have exactly one implementation and it is the platform's: the same
 * ones the cloud AI's macro tools apply, so a macro built by hand reads the
 * same as the same macro written by the AI. A copy of them in TypeScript is
 * what this deliberately is not -- it could not see the macro actions a plugin
 * registered at runtime, and would mark every one of those steps wrong.
 *
 * Every macro in one call, because the macro LIST marks its rows too and a
 * project's worth of macros must not be a project's worth of requests. Nothing
 * here blocks a save; a half-built step is what editing looks like.
 */
export async function validateMacros(
  macros: { id: string; steps: unknown[]; triggers?: unknown[] }[],
): Promise<Record<string, { issues: MacroIssue[] }>> {
  const result = await request<{ macros: Record<string, { issues: MacroIssue[] }> }>(
    "/macros/validate",
    { method: "POST", body: JSON.stringify({ macros }) },
  );
  return result.macros;
}

// --- Scripts ---

/** One thing the script check found, by `kind`:
 *
 *  - `no_emitter`: a handler waiting for an event nothing in the project
 *    emits. `line` is the `@on_event` decorator's own line -- the handler
 *    below it is fine and the pattern is what is wrong -- and `event` is that
 *    pattern.
 *  - `startup_timer`: an `every()` started in a handler that listens only for
 *    `system.started`, which comes once per server start, so the timer stops
 *    at the script's next edit. `line` is the `every(` call's, and `event` is
 *    `system.started`.
 *  - `platform_event`: a `system.` name, which only OpenAVC sends. On an
 *    `emit(` line the call is refused; on an `@on_event` line the pattern
 *    hears nothing, since the platform never sends it. `event` is the name,
 *    and the message names the `custom.` one to use.
 *  - `platform_key`: a `state.set` or `state.delete` of a `system.` or `isc.`
 *    key, which is refused when it runs. `event` is the key as written.
 *  - `platform_source`: a `state.set` tagged with a source OpenAVC tags its
 *    own writes with (`isc`, `system`, ...), which is refused when it runs.
 *    `event` is the key.
 *  - `not_one_value`: a `state.set` whose value is written as a list, a dict, a
 *    set or a tuple, which is refused when it runs. `event` is the key.
 *  - `device_key`: a `state.set` of a `device.` key, which runs and lasts until
 *    the device's next report. `event` is the key.
 *  - `ui_key`: a `state.set` of a `ui.` key that changes nothing on a panel:
 *    the project has no control with that id, or the panel does not draw that
 *    property on it. `event` is the key, and `message` names the control or
 *    the properties the panel draws on it. */
export interface ScriptIssue {
  kind:
    | "no_emitter"
    | "startup_timer"
    | "platform_event"
    | "platform_key"
    | "platform_source"
    | "not_one_value"
    | "device_key"
    | "ui_key";
  line: number;
  event: string;
  message: string;
}

/**
 * Ask the platform which handlers in these scripts can never run, and which
 * timers stop at the script's next edit.
 *
 * The script half of the dead-control failure: `@on_event("custom.start")` in
 * a project where no macro step, no control action and no other script ever
 * emits that name. Nothing raises and nothing is logged, and the handler
 * itself can be perfectly correct, so the search goes to the projector and
 * the cable.
 *
 * `source` is an OVERRIDE, not a requirement: the editor holds one file open
 * and wants a mark on every row of the list beside it, so a script named
 * without its text is checked as it is on disk. The emitting side -- macros,
 * controls, the other scripts -- is the server's to read, which is the whole
 * reason this is not a rule in the browser.
 */
export async function validateScripts(
  scripts: { id: string; source?: string }[],
): Promise<Record<string, { issues: ScriptIssue[] }>> {
  const result = await request<{ scripts: Record<string, { issues: ScriptIssue[] }> }>(
    "/scripts/validate",
    { method: "POST", body: JSON.stringify({ scripts }) },
  );
  return result.scripts;
}


export async function getScriptSource(
  id: string
): Promise<{ script_id: string; file: string; source: string }> {
  return request(`/scripts/${id}/source`);
}

export async function saveScriptSource(
  id: string,
  source: string
): Promise<{ status: string }> {
  return request(`/scripts/${id}/source`, {
    method: "PUT",
    body: JSON.stringify({ source }),
  });
}

export async function createScript(data: {
  id: string;
  file: string;
  description?: string;
  source?: string;
  enabled?: boolean;
}): Promise<{ status: string; id: string }> {
  return request("/scripts", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function deleteScript(
  id: string
): Promise<{ status: string }> {
  return request(`/scripts/${id}`, { method: "DELETE" });
}

export async function reloadScripts(): Promise<{
  status: string;
  handlers: number;
  errors?: Record<string, string>;
  abandoned?: Record<string, AbandonedScriptLoad>;
  runtime?: Record<string, ScriptRuntimeError>;
}> {
  return request("/scripts/reload", { method: "POST" });
}

export async function reloadScript(id: string): Promise<{
  status: string;
  handlers?: number;
  error?: string;
  old_script_preserved?: boolean;
  errors?: Record<string, string>;
  abandoned?: Record<string, AbandonedScriptLoad>;
  runtime?: Record<string, ScriptRuntimeError>;
}> {
  return request(`/scripts/${id}/reload`, { method: "POST" });
}

/** A script load the server gave up on. `running` means a thread of it is
 *  still going and only a restart will clear it. */
export interface AbandonedScriptLoad {
  attempts: number;
  running: boolean;
  since: number;
}

/** A script that loaded fine and then threw while doing its job: a handler
 *  that raised, one that timed out, a function a control called. `count` is
 *  every failure since it last loaded; the rest describe the most recent one. */
export interface ScriptRuntimeError {
  count: number;
  handler: string;
  event: string;
  error: string;
  traceback: string;
  at: number;
}

export async function getScriptErrors(): Promise<{
  errors: Record<string, string>;
  abandoned: Record<string, AbandonedScriptLoad>;
  runtime: Record<string, ScriptRuntimeError>;
}> {
  const data = await request<{
    errors: Record<string, string>;
    abandoned?: Record<string, AbandonedScriptLoad>;
    runtime?: Record<string, ScriptRuntimeError>;
  }>("/scripts/errors");
  return {
    errors: data.errors ?? {},
    abandoned: data.abandoned ?? {},
    runtime: data.runtime ?? {},
  };
}

export async function getScriptReferences(): Promise<ScriptReference[]> {
  const data = await request<{ references: ScriptReference[] }>("/scripts/references");
  return data.references;
}

/** One parameter of a script function, as the script itself declares it. */
export interface ScriptFunctionParam {
  name: string;
  required: boolean;
  default?: unknown;
  /** Only present where the script says something: an annotation, or the
   *  type of a non-None default. Absent means the Builder guesses nothing. */
  type?: string;
}

export interface ScriptFunction {
  script: string;
  function: string;
  doc: string;
  /** What a control must pass, picked from the signature rather than typed. */
  params: ScriptFunctionParam[];
  /** The function takes **kwargs, so extra named values are allowed. */
  accepts_extra: boolean;
}

export async function getScriptFunctions(): Promise<ScriptFunction[]> {
  return (await request<{ functions: ScriptFunction[] }>("/scripts/functions")).functions;
}
