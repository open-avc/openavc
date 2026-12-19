"use strict";
// Loads the project-store save loop (projectStoreSave.ts — React-free pure
// async logic, only `import type` deps which esbuild strips) and drives
// runSaveWithRetry with fakes to pin its async contract: a caller that awaits
// it must see the FINAL underlying write, not just the first failed attempt,
// and a persistent failure must stop after the retry budget instead of looping
// forever. Mirrors ui_builder_helpers_harness.cjs. The Python wrapper skips
// when the Node toolchain or esbuild is absent rather than failing the
// Python-only CI gate.
const fs = require("fs");
const path = require("path");

const helpersPath = process.argv[2];
const src = fs.readFileSync(helpersPath, "utf8");

const esbuild = require("esbuild");
const { code } = esbuild.transformSync(src, { loader: "ts", format: "cjs" });
const moduleObj = { exports: {} };
const fn = new Function("exports", "require", "module", "__filename", "__dirname", code);
fn(moduleObj.exports, require, moduleObj, helpersPath, path.dirname(helpersPath));
const H = moduleObj.exports;

const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Build a deps object over a mutable fake state, recording backoff sleeps.
function makeDeps(overrides) {
  const state = {
    saving: false, savePending: false, dirty: false,
    etag: '"1"', revision: 1, conflictDetected: false, error: null,
  };
  const sleeps = [];
  const deps = {
    getProject: () => ({ id: "p" }),
    getEtag: () => state.etag,
    getGeneration: () => 0,
    newOperationId: () => "op-1",
    saveProject: async () => ({ etag: '"2"' }),
    // The real one reads the server's answer (projectStore.saveFailureKind,
    // covered by the vitest suite). Here a fake marks its kind on the error;
    // an unmarked one is a failure that said nothing, sent again.
    classify: (e) => (e && e.__conflict ? "conflict" : (e && e.__kind) || "unknown"),
    conflictMessage: (e) => e.message,
    conflictRevision: (e) => (e && typeof e.revision === "string" ? e.revision : null),
    // The real one unwraps an ApiError and gives an expired session its own
    // sentence (projectStore.saveFailureMessage, covered by the vitest suite).
    // Here it only has to be a function of the thrown value.
    failureMessage: (e) => String(e),
    setState: (patch) => Object.assign(state, patch),
    sleep: async (ms) => { sleeps.push(ms); },
    ...overrides,
  };
  return { deps, state, sleeps };
}

async function main() {
  const results = {};

  // Success on the first try: one write, no backoff.
  {
    let calls = 0;
    const { deps, state, sleeps } = makeDeps({
      saveProject: async () => { calls++; return { etag: '"5"' }; },
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.m307_success_first_try = {
      pass: outcome === "saved" && calls === 1 && sleeps.length === 0 &&
        state.etag === '"5"' && state.revision === "5" && state.error === null,
      detail: { outcome, calls, sleeps, etag: state.etag, revision: state.revision },
    };
  }

  // THE contract: two transient failures then success — the promise resolves
  // only AFTER the third (successful) write. Old code resolved at calls===1.
  {
    let calls = 0;
    const { deps, state, sleeps } = makeDeps({
      saveProject: async () => { calls++; if (calls < 3) throw new Error("network"); return { etag: '"2"' }; },
    });
    const outcome = await H.runSaveWithRetry(deps);
    const callsAtResolve = calls;  // read right after the awaited promise settled
    results.m307_retries_then_succeeds = {
      pass: outcome === "saved" && callsAtResolve === 3 &&
        eq(sleeps, [1000, 2000]) && state.error === null && state.saving === false,
      detail: { outcome, callsAtResolve, sleeps, error: state.error },
    };
  }

  // Persistent failure stops after the retry budget (1 initial + 2 retries) and
  // resolves "failed" — it does NOT loop forever (if it did, this awaits hangs).
  {
    let calls = 0;
    const { deps, state, sleeps } = makeDeps({
      saveProject: async () => { calls++; throw new Error("down"); },
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.m307_persistent_failure_stops = {
      pass: outcome === "failed" && calls === 3 && eq(sleeps, [1000, 2000]) &&
        typeof state.error === "string" && state.saving === false,
      detail: { outcome, calls, sleeps, error: state.error },
    };
  }

  // A save waiting to be tried again waits in a state of its own: the wait is
  // never written as the save's failure, and the failure is said once, when
  // the tries are spent.
  {
    const patches = [];
    const { deps, state } = makeDeps({
      saveProject: async () => { throw new Error("down"); },
    });
    const set = deps.setState;
    deps.setState = (patch) => { patches.push(patch); set(patch); };
    const outcome = await H.runSaveWithRetry(deps);
    const waits = patches.filter((p) => p.saveRetryIn != null).map((p) => p.saveRetryIn);
    const errors = patches.filter((p) => typeof p.error === "string").map((p) => p.error);
    results.retry_wait_is_not_a_failure = {
      pass: outcome === "failed" && eq(waits, [1, 2]) && errors.length === 1 &&
        state.saveRetryIn === null,
      detail: { outcome, waits, errors, saveRetryIn: state.saveRetryIn },
    };
  }

  // A version conflict is never retried — one write, no backoff.
  {
    let calls = 0;
    const { deps, state, sleeps } = makeDeps({
      saveProject: async () => {
        calls++;
        const e = new Error("conflict!"); e.__conflict = true; throw e;
      },
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.m307_conflict_no_retry = {
      pass: outcome === "conflict" && calls === 1 && sleeps.length === 0 &&
        state.conflictDetected === true && state.error === "conflict!",
      detail: { outcome, calls, conflictDetected: state.conflictDetected },
    };
  }

  // A save whose answer was lost is sent again as itself: the same project,
  // the same If-Match, the same operation id, so the server can recognise it.
  {
    const sent = [];
    let ids = 0;
    const { deps } = makeDeps({
      newOperationId: () => `op-${++ids}`,
      saveProject: async (project, etag, operation) => {
        sent.push([project, etag, operation]);
        if (sent.length === 1) throw new TypeError("Failed to fetch");
        return { etag: '"2"' };
      },
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.lost_answer_resends_the_same_save = {
      pass: outcome === "saved" && sent.length === 2 && sent[0][0] === sent[1][0] &&
        sent[0][1] === sent[1][1] && sent[1][2] === "op-1",
      detail: { outcome, sent: sent.map(([, etag, op]) => [etag, op]) },
    };
  }

  // An answer that will be the same is not tried again: one write.
  {
    let calls = 0;
    const { deps, state } = makeDeps({
      saveProject: async () => {
        calls++;
        const e = new Error("refused"); e.__kind = "final"; throw e;
      },
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.final_answer_not_tried_again = {
      pass: outcome === "failed" && calls === 1 && typeof state.error === "string",
      detail: { outcome, calls },
    };
  }

  // Editing during the save keeps the store dirty so the caller re-saves.
  {
    let projCalls = 0;
    const A = { id: "A" }, B = { id: "B" };
    const { deps, state } = makeDeps({
      getProject: () => { projCalls++; return projCalls === 1 ? A : B; },
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.m307_edit_during_save_keeps_dirty = {
      pass: outcome === "saved" && state.dirty === true,
      detail: { outcome, dirty: state.dirty },
    };
  }

  // The ETag is an opaque token: whatever the server sent, quotes stripped
  // and nothing else. It used to be parsed as an integer, which is what made a
  // stale tab's "0" agree with a freshly restarted server.
  {
    const { deps, state } = makeDeps({
      saveProject: async () => ({ etag: '"9d24571b-0"' }),
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.revision_token_kept_verbatim = {
      pass: outcome === "saved" && state.revision === "9d24571b-0" &&
        state.etag === '"9d24571b-0"',
      detail: { outcome, revision: state.revision, etag: state.etag },
    };
  }

  // No ETag on the response is the only case that leaves revision null.
  {
    const { deps, state } = makeDeps({
      saveProject: async () => ({}),
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.revision_null_when_no_etag = {
      pass: outcome === "saved" && state.revision === null && state.etag === null,
      detail: { outcome, revision: state.revision, etag: state.etag },
    };
  }

  // No project loaded → no-op, nothing written.
  {
    let calls = 0;
    const { deps } = makeDeps({
      getProject: () => null,
      saveProject: async () => { calls++; return { etag: '"2"' }; },
    });
    const outcome = await H.runSaveWithRetry(deps);
    results.m307_noop_when_no_project = { pass: outcome === "noop" && calls === 0, detail: { outcome, calls } };
  }

  process.stdout.write(JSON.stringify(results));
}

main().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
