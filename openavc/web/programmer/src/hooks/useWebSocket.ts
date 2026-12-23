import { useEffect } from "react";
import { actOnProjectReload, reloadStillNeeded, type ProjectReloadMessage } from "./projectReload";
import * as ws from "../api/wsClient";
import { useConnectionStore } from "../store/connectionStore";
import { useLogStore } from "../store/logStore";
import type { GroupCommandResult, LogEntry, PlacedResult, StepPathSegment } from "../store/logStore";
import { useProjectStore } from "../store/projectStore";
import { useUIBuilderStore } from "../store/uiBuilderStore";
import { useUiFilesStore } from "../store/uiFilesStore";
import { useThemeFilesStore } from "../store/themeFilesStore";
import { useScriptErrorsStore } from "../store/scriptErrorsStore";
import { applyDiscoveryMessage } from "../store/discoveryStore";
import { applySkipMessage } from "./skipNotices";
import { usePluginStore } from "../store/pluginStore";
import { usePanelDevicesStore } from "../store/panelDevicesStore";
import { useDriverBuilderStore } from "../store/driverBuilderStore";
import { invalidatePluginMacroActions } from "../components/macros/pluginMacroActions";
import { completedRun } from "../components/macros/triggerRuns";
import { showSuccess, showInfo, showError, useToastStore } from "../store/toastStore";
import type { ProjectConfig } from "../api/types";
import { BASE } from "../api/base";
import { waitForServerReady } from "../api/serverReady";
import { askStartupStatus } from "../api/startupStatus";
import { startFailureNotice } from "./startFailureNotice";
import { versionChangeNotice } from "./versionChangeNotice";

// How long the "just fired" highlight stays lit on a trigger card after a
// trigger.fired message.
const TRIGGER_FIRED_FLASH_MS = 1500;

/** What the Programmer says when the server closes its socket because the
 *  page is at an address it does not take for its own (ws.ANOTHER_PAGE_CLOSE). */
export const ADDRESS_NOT_ACCEPTED =
  "This system did not accept the Programmer opened at this address. If a proxy is in front of it, " +
  "the proxy has to pass on the address the Programmer was opened at.";

// Messages that only tell a store something changed on the server, by type.
const CHANGE_NOTICES = new Map<string, () => void>([
  // A file in the project's ui/ folder changed somewhere else — the AI,
  // another session, a drop on a second browser. The store's counter rides
  // on every custom control's URL in the design canvas, so bumping it here
  // redraws them against what is now on disk. Our own writes bump it
  // directly and simply arrive here a second time, which is harmless.
  ["ui.files", () => useUiFilesStore.getState().bump()],
  // One of the project's saved themes changed somewhere else, or a project
  // that replaced this one brought its own. The UI Builder reads its theme
  // list and the theme it draws again on the store's counter.
  ["themes.changed", () => useThemeFilesStore.getState().bump()],
  // What is failing in the scripts changed: one failed while running, did not
  // load, or was given up on, or stopped failing. The Scripts view re-asks the
  // server's record on this (useScriptErrorsRefresh).
  ["script.errors.changed", () => useScriptErrorsStore.getState().bump()],
]);

// The project was just replaced by a refetch. Drop the UI Builder's undo
// history only if the refetch moved a section those entries would overwrite,
// and say so when it does.
//
// The engine broadcasts project.reloaded on every apply and every bookkeeping
// persist, so this runs for a device's learned config, a discovery add, a
// fleet push and a plain reconnect as much as for an edit made elsewhere.
// Clearing on all of them left the user with a Ctrl+Z that reverted an older
// change instead of the one they had just made.
/** Where a running step sits in the tree. The server sends it as step_path
 *  (e.g. [2, "then", 0]), consumed verbatim rather than inferred from
 *  total_steps deltas, which is ambiguous when a branch's length equals its
 *  parent's; the flat index when it is absent. */
function stepPathOf(msg: Record<string, unknown>, stepIndex: number): StepPathSegment[] {
  return Array.isArray(msg.step_path) ? (msg.step_path as StepPathSegment[]) : [stepIndex];
}

/** Each macro's running step, by the path its last `running` frame named:
 *  what a later frame about that step (it was skipped) belongs to. Per macro,
 *  because a macro a Run Macro step calls names its own steps in between. */
const runningStepPaths = new Map<string, StepPathSegment[]>();

/** Where a frame about one of macro `macroId`'s steps belongs: the step its
 *  last `running` frame named, when the frame names that step's index or none
 *  (a condition's answer, a group's results, a skip); else the flat index. */
function placeOf(macroId: string, stepIndex?: number): PlacedResult {
  const path = runningStepPaths.get(macroId);
  if (path && namesStep(path, stepIndex)) return { macroId, stepPath: path };
  return { macroId, stepPath: [stepIndex ?? useLogStore.getState().macroProgress.stepIndex ?? -1] };
}

/** Whether a running step's path is the step a frame names: any, for a frame
 *  that names no index. */
function namesStep(path: StepPathSegment[], stepIndex: number | undefined): boolean {
  return stepIndex === undefined || path[path.length - 1] === stepIndex;
}

/** A `macro.running` frame: a macro already running as this Programmer
 *  connected, how many runs of it, and the step last named, if one was. */
function takeMacroRunning(msg: Record<string, unknown>) {
  useLogStore.getState().joinMacroRuns({
    macroId: msg.macro_id as string, count: msg.count as number, totalSteps: msg.total_steps as number,
  });
  if (msg.step_path) takeMacroProgress({ ...msg, status: "running" });
}

/** A `macro.progress` frame. Only a `running` one names its step; every other
 *  (a condition's answer, a group's results, a step that was skipped) belongs
 *  to the step last named. */
function takeMacroProgress(msg: Record<string, unknown>) {
  const store = useLogStore.getState();
  const stepIndex = store.macroProgress.stepIndex ?? -1;
  const macroId = msg.macro_id as string;
  if (msg.status === "running") {
    const index = msg.step_index as number;
    const stepPath = stepPathOf(msg, index);
    runningStepPaths.set(macroId, stepPath);
    store.setMacroProgress({
      macroId,
      stepIndex: index,
      totalSteps: msg.total_steps as number,
      status: "running",
      activeStepPath: stepPath,
    });
  } else if (msg.status === "evaluated" && msg.action === "conditional") {
    store.addConditionalResult({
      ...placeOf(macroId),
      stepIndex,
      conditionResult: msg.condition_result as boolean,
      branch: msg.branch as "then" | "else",
      conditionKey: msg.condition_key as string,
      conditionOperator: msg.condition_operator as string,
      actualValue: msg.actual_value,
    });
  } else if (msg.status === "group_complete" && msg.action === "group.command") {
    store.addGroupResult({
      ...placeOf(macroId),
      stepIndex,
      group: msg.group as string,
      command: msg.command as string,
      deviceResults: msg.device_results as GroupCommandResult["deviceResults"],
    });
  } else if (msg.status === "skipped") {
    // A step its own setting held back (an Ask for Help inside its cooldown),
    // in the reason table's words.
    store.addStepSkip({
      ...placeOf(macroId),
      action: msg.action as string,
      code: msg.code as string,
      message: msg.message as string,
      at: Date.now(),
    });
  }
}

const MACRO_STEP_FRAMES = new Map([
  ["macro.running", takeMacroRunning],
  ["macro.progress", takeMacroProgress],
]);

function dropStaleUndoHistory(before: ProjectConfig | null, changed?: readonly string[] | null) {
  const after = useProjectStore.getState().project;
  const cleared = useUIBuilderStore.getState().clearUndoHistoryIfStale(before, after, changed);
  if (cleared) {
    showInfo("Project modified externally. Undo history was cleared, so Ctrl+Z starts from here");
  }
}

/** The sections moved by every notice so far and this one's, or null once a
 *  notice did not say (then the refetch compares the sections itself). */
function joinChanged(
  sofar: Set<string> | null | undefined,
  changed: string[] | null | undefined,
): Set<string> | null {
  if (!Array.isArray(changed) || sofar === null) return null;
  return new Set([...(sofar ?? []), ...changed]);
}

export function useWebSocket() {
  const setConnected = useConnectionStore((s) => s.setConnected);
  const applyStateUpdate = useConnectionStore((s) => s.applyStateUpdate);
  const setFullState = useConnectionStore((s) => s.setFullState);

  useEffect(() => {
    // Bumped on every reconnect, disconnect and unmount: a readiness wait left
    // over from an earlier connection sees it and stops, rather than loading
    // after a newer connection already has.
    let connection = 0;
    let connectedBefore = false;
    // A reconnect that lands on a start that failed says so, with the reason.
    const startFailure = startFailureNotice();
    // A reconnect that lands on another version says to reload.
    const versionChange = versionChangeNotice();

    // Helper: sync state + subscribe logs (used on initial connect AND reconnects)
    const syncOnConnect = () => {
      setConnected(true);
      // The server sends state.snapshot on WS connect, so we rely on
      // that instead of a separate REST fetch. This eliminates the race
      // where state changes between REST response and WS subscription.
      // Re-subscribe to log stream
      ws.send({ type: "log.subscribe" });
      useLogStore.getState().setLogSubscribed(true);
      // A reconnect waits for the server to answer REST before loading
      // (api/serverReady.ts): this server serves the socket only once it is
      // ready, so the wait ends at its first answer, but an earlier release
      // (after a rollback) admits it while still starting. A failed start
      // the wait ends on is shown. The first connect follows a page the
      // server only serves once it is up.
      const reconnect = connectedBefore;
      connectedBefore = true;
      if (!reconnect) {
        loadFromServer();
        // What this start went on past, which nothing else on the first
        // connect asks.
        const firstConnection = connection;
        void askStartupStatus(`${BASE}/startup-status`, { cache: "no-store" }).then(({ status }) => {
          if (!status || firstConnection !== connection) return;
          startFailure.heard(status);
          versionChange.heard(status);
        });
        return;
      }
      const thisConnection = ++connection;
      void waitForServerReady(() => thisConnection === connection).then((status) => {
        versionChange.heard(status);
        if (!startFailure.heard(status)) return;
        loadFromServer();
        // What the scripts did while the socket was down, a restart's loads
        // included, was said to nobody.
        useScriptErrorsStore.getState().bump();
      });
    };

    const loadFromServer = () => {
      // Load plugins + their UI extensions on every (re)connect. plugin.* events
      // only fire on changes, not on a fresh connect, so without this the UI
      // Builder's plugin-element config form has no schema after a reload and
      // falls back to the raw-JSON editor.
      usePluginStore.getState().load();
      // The panels waiting for approval, and the approved ones. The push
      // below carries every change after this, so a missed one is harmless.
      usePanelDevicesStore.getState().load();
      // Always load server state first on reconnect to avoid overwriting
      // external changes with stale local data
      const store = useProjectStore.getState();
      const wasDirty = store.dirty;
      const before = store.project;
      const revisionBefore = store.revision;
      store.load().then((refetched) => {
        // load() resolves false when it skipped the refetch because of
        // local unsaved changes — the project was NOT replaced, so a
        // network blip mid-edit must not wipe undo history or claim a
        // reload happened.
        if (!refetched) return;
        // Project replaced from server. Only the UI Builder snapshots whose
        // section actually moved are stale; a reconnect that refetches an
        // unchanged project must leave the history alone.
        // The same revision is the same project: nothing moved under the history.
        const sameRevision = revisionBefore != null && useProjectStore.getState().revision === revisionBefore;
        dropStaleUndoHistory(before, sameRevision ? [] : null);
        if (wasDirty) {
          showSuccess("Project reloaded from server. Local changes may need to be re-applied");
        }
      }).catch(console.error);
    };

    // Connect WebSocket — server will send state.snapshot + ui.definition on connect
    ws.connect();

    // Subscribe to connect/disconnect lifecycle events
    const unsubConnect = ws.onConnect(() => {
      syncOnConnect();
    });

    const unsubDisconnect = ws.onDisconnect((close) => {
      const thisDrop = ++connection;
      setConnected(false);
      if (close.code === ws.ANOTHER_PAGE_CLOSE) {
        useToastStore.getState().addToast(ADDRESS_NOT_ACCEPTED, "error", 0);
      }
      useLogStore.getState().setLogSubscribed(false);
      useLogStore.getState().clearMacroRuns();
      useLogStore.getState().clearSkips();
      // Why the socket is down, from the server's run-state record: a start
      // that failed keeps the socket out (and, with a password, a restart
      // ends this tab's session first), so its reason is asked for here. A
      // server that is not answering says nothing; the reconnect asks again.
      void askStartupStatus(`${BASE}/startup-status`, { cache: "no-store" }).then(({ status }) => {
        if (status && thisDrop === connection) startFailure.heard(status);
      });
    });

    // Debounce project reloads to avoid rapid-fire refetches. The last
    // notice's revision decides whether the refetch is still wanted.
    let reloadTimer: ReturnType<typeof setTimeout> | null = null;
    let reloadRevision: string | null | undefined;
    // The sections every notice in the window moved, or null once one did
    // not say (undefined until a notice arrives).
    let reloadChanged: Set<string> | null | undefined;
    const debouncedProjectReload = (revision: string | null | undefined, changed?: string[] | null) => {
      if (reloadTimer) clearTimeout(reloadTimer);
      reloadRevision = revision;
      reloadChanged = joinChanged(reloadChanged, changed);
      reloadTimer = setTimeout(() => {
        const moved = reloadChanged ? [...reloadChanged] : null;
        reloadChanged = undefined;
        if (!reloadStillNeeded(useProjectStore.getState().revision, reloadRevision)) return;
        const before = useProjectStore.getState().project;
        useProjectStore.getState().load().then((refetched) => {
          // Same guard as syncOnConnect: the user may have started editing
          // during the debounce window, making load() skip the refetch.
          if (refetched) {
            dropStaleUndoHistory(before, moved);
          }
        });
      }, 300);
    };

    const reloadEffects = {
      getStore: () => useProjectStore.getState(),
      whenSaved: () => useProjectStore.getState().whenSaved(),
      refetch: debouncedProjectReload,
      warn: showInfo,
    };

    // Plugin events arrive in bursts during engine reload (2N events for N
    // plugins); debounce so we issue at most one listPlugins+extensions fetch
    // per burst.
    let pluginRefreshTimer: ReturnType<typeof setTimeout> | null = null;
    const debouncedPluginRefresh = () => {
      if (pluginRefreshTimer) clearTimeout(pluginRefreshTimer);
      pluginRefreshTimer = setTimeout(() => {
        usePluginStore.getState().load();
      }, 300);
    };

    // Track transient timers so an unmount / StrictMode double-mount / WS-auth
    // bounce can't orphan them. An orphaned timer mutates global store state
    // after this hook is gone — worst case a stale macro-reset or trigger-clear
    // timer firing after re-login and stomping fresh state.
    const macroResetTimers = new Set<ReturnType<typeof setTimeout>>();
    // trigger.pending auto-clear timers, keyed by trigger_id: the server
    // re-emits trigger.pending for the same id on every debounce reset, so we
    // cancel the prior timer before arming a new one (otherwise an old timer
    // clears a freshly re-armed pending entry mid-wait).
    const triggerClearTimers = new Map<string, ReturnType<typeof setTimeout>>();
    const cancelTriggerClear = (triggerId: string) => {
      const existing = triggerClearTimers.get(triggerId);
      if (existing) {
        clearTimeout(existing);
        triggerClearTimers.delete(triggerId);
      }
    };
    // trigger.fired "just fired" highlight auto-clear timers, keyed by trigger_id.
    // A rapid re-fire re-arms the timer so the flash restarts cleanly.
    const firedClearTimers = new Map<string, ReturnType<typeof setTimeout>>();

    const unsub = ws.onMessage((msg) => {
      // Full state snapshot (sent by server on WS connect)
      if (msg.type === "state.snapshot" && msg.state) {
        setFullState(msg.state as Record<string, unknown>);
      }

      // Incremental state updates
      if (msg.type === "state.update" && msg.changes) {
        applyStateUpdate(msg.changes as Record<string, unknown>);
      }

      // Explicit key removals (sent when state.delete() is called server-side)
      if (msg.type === "state.delete" && Array.isArray(msg.keys)) {
        useConnectionStore.getState().applyStateDelete(msg.keys as string[]);
      }

      CHANGE_NOTICES.get(msg.type as string)?.();

      // A fire or a run that did not go ahead, and the fire or start that
      // ends that note (skipNotices.ts).
      applySkipMessage(msg);

      // Project was modified: by this tab through a dedicated endpoint, by
      // another session, the AI, a fleet push. projectReload.ts decides which.
      if (msg.type === "project.reloaded") {
        void actOnProjectReload(msg as unknown as ProjectReloadMessage, reloadEffects);
      }

      // Log streaming
      if (msg.type === "log.entry") {
        useLogStore.getState().addLogEntry({
          timestamp: msg.timestamp as number,
          level: msg.level as string,
          source: msg.source as string,
          category: msg.category as string,
          message: msg.message as string,
          device: (msg.device as string) ?? "",
        });
      }

      if (msg.type === "log.history" && Array.isArray(msg.entries)) {
        const entries = msg.entries as Array<Omit<LogEntry, "id" | "device"> & { device?: string }>;
        useLogStore.getState().addLogBatch(
          entries.map((e) => ({ ...e, device: e.device ?? "" })),
        );
      }

      // Command / state ack — show toast on failure
      if (msg.type === "command.ack" && msg.success === false) {
        showError(msg.error as string || "Command failed");
      }

      if (msg.type === "state.set.ack" && msg.success === false) {
        showError(msg.error as string || "Failed to set state");
      }

      // Generic error frame. Every message type that has no ack of its own
      // reports failure this way — including all the ui.* events, so without
      // this branch a failed action in the panel preview was silent.
      // source_type is present when the server knew which message failed, and
      // absent for connection-level failures (rate limit, malformed JSON).
      if (msg.type === "error") {
        const detail = (msg.message as string) || "WebSocket error";
        showError(msg.source_type ? `${msg.source_type}: ${detail}` : detail);
      }

      // Macro progress events
      if (msg.type === "macro.started") {
        useLogStore.getState().startMacroRun(msg.macro_id as string);
        useLogStore.getState().setMacroProgress({
          totalSteps: msg.total_steps as number,
        });
      }

      MACRO_STEP_FRAMES.get(msg.type as string)?.(msg);

      // Macro step error (emitted even when stop_on_error is false)
      if (msg.type === "macro.step_error") {
        useLogStore.getState().addStepError({
          ...placeOf(msg.macro_id as string, msg.step_index as number),
          stepIndex: msg.step_index as number,
          action: msg.action as string,
          device: (msg.device as string) ?? "",
          group: (msg.group as string) ?? "",
          command: (msg.command as string) ?? "",
          error: msg.error as string,
          message: (msg.message as string) || (msg.error as string),
          description: (msg.description as string) ?? "",
        });
      }

      if (msg.type === "macro.completed") {
        const completedId = msg.macro_id as string;
        // The run reached the end either way; `outcome` is how it went. A run
        // that stepped over three dead devices used to finish in this branch
        // marked "completed", in the same green as a clean one, with the only
        // trace in the step-error list beside it.
        const ranClean = msg.outcome !== "failed";
        const finish = ranClean ? "completed" : "error";
        useLogStore.getState().finishMacroRun(
          completedId,
          finish,
          ranClean
            ? undefined
            : `${msg.failed_steps as number} step(s) failed`,
        );
        useLogStore.getState().setMacroProgress({
          macroId: completedId,
          status: finish,
        });
        // Auto-reset after a brief moment, but only if still showing this macro
        const resetTimer = setTimeout(() => {
          macroResetTimers.delete(resetTimer);
          if (useLogStore.getState().macroProgress.macroId === completedId) {
            useLogStore.getState().resetMacroProgress();
          }
        }, 2000);
        macroResetTimers.add(resetTimer);
      }

      if (msg.type === "macro.error" || msg.type === "macro.cancelled") {
        const errorId = msg.macro_id as string;
        const status = msg.type === "macro.cancelled" ? "cancelled" : "error";
        useLogStore.getState().finishMacroRun(errorId, status, msg.error as string);
        useLogStore.getState().setMacroProgress({
          macroId: errorId,
          status,
        });
        const resetTimer = setTimeout(() => {
          macroResetTimers.delete(resetTimer);
          if (useLogStore.getState().macroProgress.macroId === errorId) {
            useLogStore.getState().resetMacroProgress();
          }
        }, 3000);
        macroResetTimers.add(resetTimer);
      }

      // Trigger pending / queued events
      if (msg.type === "trigger.pending") {
        const triggerId = msg.trigger_id as string;
        const armedAt = Date.now();
        useLogStore.getState().setTriggerPending(triggerId, {
          reason: msg.reason as "debounce" | "delay",
          waitSeconds: msg.wait_seconds as number,
          timestamp: armedAt,
        });
        // Cancel any prior auto-clear for this trigger before arming a new one,
        // so a debounce re-arm can't have its old timer clear the fresh entry.
        cancelTriggerClear(triggerId);
        const clearMs = ((msg.wait_seconds as number) ?? 5) * 1000 + 500;
        const clearTimer = setTimeout(() => {
          triggerClearTimers.delete(triggerId);
          // Only clear if the pending entry is still the one this timer armed
          // (a newer pending/queued would carry a different timestamp).
          if (useLogStore.getState().triggerPending[triggerId]?.timestamp === armedAt) {
            useLogStore.getState().setTriggerPending(triggerId, null);
          }
        }, clearMs);
        triggerClearTimers.set(triggerId, clearTimer);
      }

      if (msg.type === "trigger.queued") {
        const triggerId = msg.trigger_id as string;
        // A queued state supersedes any pending countdown — drop its clear timer.
        cancelTriggerClear(triggerId);
        useLogStore.getState().setTriggerPending(triggerId, {
          reason: "queued",
          queuePosition: msg.queue_position as number,
          timestamp: Date.now(),
        });
      }

      // Clear trigger pending when it fires, and flash the "just fired" highlight.
      if (msg.type === "trigger.fired") {
        const triggerId = msg.trigger_id as string;
        cancelTriggerClear(triggerId);
        useLogStore.getState().setTriggerPending(triggerId, null);
        useLogStore.getState().setTriggerFired(triggerId, true);
        const priorFlash = firedClearTimers.get(triggerId);
        if (priorFlash) clearTimeout(priorFlash);
        const flashTimer = setTimeout(() => {
          firedClearTimers.delete(triggerId);
          useLogStore.getState().setTriggerFired(triggerId, false);
        }, TRIGGER_FIRED_FLASH_MS);
        firedClearTimers.set(triggerId, flashTimer);
      }

      // How that fire actually went. The flash above says only that something
      // happened -- it looks identical for a trigger whose macro failed -- so
      // this is what the card reads to say whether it worked.
      if (msg.type === "trigger.completed") {
        // A manual "Fire now" is marked `test` and deliberately does not
        // become the trigger's record: the button reports its own result, and
        // overwriting here would erase the overnight failure somebody opened
        // the IDE to look at.
        if (msg.trigger_type !== "test") {
          useLogStore.getState().setTriggerRun(msg.trigger_id as string, completedRun(msg));
        }
      }

      // A Discovery scan's progress, the devices it finds and its end.
      if (typeof msg.type === "string" && msg.type.startsWith("discovery.")) {
        applyDiscoveryMessage(msg);
      }

      // A panel asked to connect, or one was approved, denied, renamed,
      // revoked or aged out, or Panel access was saved. Programmer clients
      // only; the notice and the Dashboard's Panels card read the store.
      if (msg.type === "panel.devices.changed") {
        usePanelDevicesStore.getState().applyChange(msg);
      }

      // A driver was installed, updated or removed, by this tab or any other
      // door (Discovery, a device page, the assistant, an upload, a project
      // that brought its drivers). Drivers > Installed and the Builder follow.
      if (msg.type === "drivers.changed") {
        useDriverBuilderStore.getState().refreshDriverLists().catch(console.error);
      }

      // Plugin events — refresh plugin list AND macro builder's plugin
      // actions cache so newly-enabled plugins show up in Add Step without
      // a page reload.
      if (
        msg.type === "plugin.started" ||
        msg.type === "plugin.stopped" ||
        msg.type === "plugin.error" ||
        msg.type === "plugin.missing"
      ) {
        debouncedPluginRefresh();
        invalidatePluginMacroActions().catch(console.error);
      }
    });

    return () => {
      connection++;
      if (reloadTimer) clearTimeout(reloadTimer);
      if (pluginRefreshTimer) clearTimeout(pluginRefreshTimer);
      macroResetTimers.forEach(clearTimeout);
      macroResetTimers.clear();
      triggerClearTimers.forEach(clearTimeout);
      triggerClearTimers.clear();
      firedClearTimers.forEach(clearTimeout);
      firedClearTimers.clear();
      unsub();
      unsubConnect();
      unsubDisconnect();
      ws.send({ type: "log.unsubscribe" });
      ws.disconnect();
      setConnected(false);
      useLogStore.getState().setLogSubscribed(false);
      useLogStore.getState().clearMacroRuns();
    };
  }, [setConnected, applyStateUpdate, setFullState]);
}
