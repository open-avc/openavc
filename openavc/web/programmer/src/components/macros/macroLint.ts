/**
 * What the platform says is incomplete about the macros on screen.
 *
 * The failure this exists for: a step saves half-built, the IDE says "Saved",
 * and in the room that step quietly does nothing. Because the save was clean
 * there is no reason to ever open that macro again, so the search goes to the
 * projector, the cable and the network. So the mark belongs on the LIST row as
 * much as inside the open editor.
 *
 * The rules are not here. They are the platform's, asked for over
 * `POST /api/macros/validate` -- the same ones the cloud AI's macro tools run,
 * and the only place that knows which macro actions a plugin registered at
 * runtime. A second copy of them in TypeScript is the disease this campaign
 * already cured once.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import type { MacroConfig } from "../../api/types";
import type { MacroIssue } from "../../api/stateClient";
import * as api from "../../api/restClient";
import { paramLabel } from "../shared/paramLabel";

export type { MacroIssue };

/** Issues by macro id. A macro with none is simply absent. */
export type MacroIssuesById = Record<string, MacroIssue[]>;

/** Long enough that typing a step's fields is one request, not one per key. */
const LINT_DEBOUNCE_MS = 1000;

/**
 * What gets posted: ids and the two lists the rules read, nothing else.
 *
 * Renaming a macro, changing its cancel group or toggling stop-on-error cannot
 * change a single finding, so they must not spend a request either -- this is
 * what the change signature is taken over.
 */
export function lintPayload(
  macros: MacroConfig[],
): { id: string; steps: unknown[]; triggers: unknown[] }[] {
  return macros.map((m) => ({
    id: m.id,
    steps: m.steps ?? [],
    triggers: m.triggers ?? [],
  }));
}

/** The issues on one row of one list. */
export function issuesAt(
  issues: MacroIssue[] | undefined,
  scope: "step" | "trigger",
  index: number,
): MacroIssue[] {
  return (issues ?? []).filter((i) => i.scope === scope && i.index === index);
}

/** What the editor calls each place a path can lead into. */
const NESTED_LABELS: Record<string, string> = {
  then_steps: "Then step",
  else_steps: "Else step",
  conditions: "Condition",
};

/**
 * Which row a message is about, in the words the editor puts on screen.
 *
 * One-based, because the editor draws a numbered list somebody is reading
 * rather than an array they are indexing. A problem inside a conditional says
 * which branch it is in ("Step 2 → Then step 1"): the sentence alone cannot,
 * and a conditional has two branches that look alike.
 */
export function issueLabel(issue: MacroIssue): string {
  const head = `${issue.scope === "trigger" ? "Trigger" : "Step"} ${issue.index + 1}`;
  const parts: string[] = [head];
  // Skip the first segment: that is the row `head` already names.
  for (const segment of issue.path.split(".").slice(1)) {
    const match = /^([a-z_]+)\[(\d+)\]$/.exec(segment);
    if (!match) continue;
    const label = NESTED_LABELS[match[1]];
    if (label) parts.push(`${label} ${Number(match[2]) + 1}`);
  }
  return parts.join(" → ");
}

/**
 * What the step and trigger forms call each field a finding can say is not
 * filled in, by the step's action or the trigger's type. Read by
 * tests/test_macro_issue_labels.py, which holds it to the platform's list of
 * required fields.
 */
export const MISSING_FIELD_LABELS: Record<string, Record<string, string>> = {
  "device.command": { device: "Device", command: "Command" },
  "group.command": { group: "Group", command: "Command" },
  delay: { seconds: "Seconds" },
  "state.set": { key: "Variable" },
  macro: { macro: "Macro" },
  "event.emit": { event: "Event" },
  conditional: { condition: "If" },
  wait_until: { condition: "Wait until", timeout: "Timeout" },
  "ui.navigate": { page: "Page" },
  "ui.subpage": { container: "Container", page: "Sub-page" },
  schedule: { cron: "Schedule" },
  state_change: { state_key: "When" },
  event: { event_pattern: "Event" },
};

/** Where a condition's state key is chosen. Its picker has no label of its
 *  own, so the sentence names the part of the form that holds it. */
const CONDITION_PLACES: Record<string, string> = {
  conditional: "If",
  wait_until: "Wait until",
};

/** A missing field said the same way whatever the step or trigger. */
const MISSING_SENTENCES: Record<string, string> = {
  "skip_if.key": "Choose a state key for Skip this step if.",
  "conditions.key": "Choose a state key.",
};

/**
 * A finding as the editor says it: by the label on the form it sits under
 * ("Device is required.", "Level Value is required."), where the platform
 * says which field is missing. Anything else keeps the platform's sentence.
 */
export function issueText(issue: MacroIssue): string {
  const { missing, action = "" } = issue;
  if (issue.same_id_as) return sameIdText(issue.same_id_as);
  if (!missing) return issue.message;
  if (missing === "param" && issue.param) {
    return `${issue.param_label || paramLabel(issue.param, undefined)} is required.`;
  }
  if (missing === "condition.key" && CONDITION_PLACES[action]) {
    return `Choose a state key for ${CONDITION_PLACES[action]}.`;
  }
  if (MISSING_SENTENCES[missing]) return MISSING_SENTENCES[missing];
  const label = MISSING_FIELD_LABELS[action]?.[missing];
  return label ? `${label} is required.` : issue.message;
}

/** A trigger that never fires because a trigger loaded after it has its id.
 *  The editor shows no trigger ids, and adding a trigger gives it a new one. */
function sameIdText({ index, macro, macro_name }: NonNullable<MacroIssue["same_id_as"]>): string {
  const other = macro ? `Trigger ${index + 1} of "${macro_name || macro}"` : `Trigger ${index + 1}`;
  return `This trigger never fires because ${other} has the same id. Delete this trigger and add it again.`;
}

/**
 * The issues, with each other macro a same-id finding points at named as the
 * list names it. Names are never posted (a rename spends no request), so they
 * are filled in here, from the macros on screen, and a rename shows at once.
 */
export function withMacroNames(issues: MacroIssuesById, macros: MacroConfig[]): MacroIssuesById {
  const names = new Map(macros.map((m) => [m.id, m.name]));
  const named: MacroIssuesById = {};
  for (const [id, list] of Object.entries(issues)) named[id] = list.map((i) => withMacroName(i, names));
  return named;
}

/** One finding, with the name of the other macro it points at, if any. */
function withMacroName(issue: MacroIssue, names: Map<string, string>): MacroIssue {
  const place = issue.same_id_as;
  if (!place || !place.macro) return issue;
  return { ...issue, same_id_as: { ...place, macro_name: names.get(place.macro) } };
}

/**
 * The issues that mean a step or trigger won't run as built: every one but a
 * warning (a Set Variable step that runs and does less than it says: on a
 * device's key, which lasts until the device's next report, or on a `ui.` key
 * that changes nothing on a panel). A warning still marks its own step.
 */
export function blockingIssues(issues: MacroIssue[] | undefined): MacroIssue[] {
  return (issues ?? []).filter((i) => !i.warning);
}

/** "1 step", "2 steps and 1 trigger" -- the summary line's subject. */
export function issueSummary(issues: MacroIssue[]): string {
  const steps = new Set(issues.filter((i) => i.scope === "step").map((i) => i.index));
  const triggers = new Set(issues.filter((i) => i.scope === "trigger").map((i) => i.index));
  const parts: string[] = [];
  if (steps.size) parts.push(`${steps.size} step${steps.size === 1 ? "" : "s"}`);
  if (triggers.size) parts.push(`${triggers.size} trigger${triggers.size === 1 ? "" : "s"}`);
  return parts.join(" and ");
}

/**
 * Keep a lint result for every macro passed in, refreshed when one changes.
 *
 * Debounced rather than per keystroke, and the first pass runs immediately:
 * a project you open and never touch is exactly the one carrying a macro that
 * has been doing nothing for months.
 *
 * A failed request keeps the last result. A dropped connection says nothing
 * about the macros, and clearing the marks on one would read as "you fixed it".
 */
export function useMacroLint(macros: MacroConfig[]): MacroIssuesById {
  const [issues, setIssues] = useState<MacroIssuesById>({});
  const macrosRef = useRef(macros);
  macrosRef.current = macros;
  const seq = useRef(0);
  const ranOnce = useRef(false);

  const signature = JSON.stringify(lintPayload(macros));

  useEffect(() => {
    const token = ++seq.current;
    // Nothing to ask about, and asking anyway would spend the first (immediate)
    // pass on the empty moment before the project has loaded.
    if (macros.length === 0) {
      setIssues({});
      return;
    }
    const run = () => {
      api
        .validateMacros(lintPayload(macrosRef.current))
        .then((result) => {
          // Latest wins: a slow reply must not overwrite a newer one.
          if (token !== seq.current) return;
          const next: MacroIssuesById = {};
          for (const [id, entry] of Object.entries(result)) {
            if (entry.issues.length) next[id] = entry.issues;
          }
          setIssues(next);
        })
        .catch(() => {
          /* keep the last result */
        });
    };
    if (!ranOnce.current) {
      ranOnce.current = true;
      run();
      return;
    }
    const handle = setTimeout(run, LINT_DEBOUNCE_MS);
    return () => clearTimeout(handle);
  }, [signature]);

  return useMemo(() => withMacroNames(issues, macros), [issues, macros]);
}
