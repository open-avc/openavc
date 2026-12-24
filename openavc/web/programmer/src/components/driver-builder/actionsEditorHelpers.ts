import type {
  DriverActionDef,
  DriverParamDef,
  DriverVisibleWhen,
  DriverVisibleWhenCondition,
} from "../../api/types";
import { asksFirst, setsItsOwnConfirm } from "../shared/commandConfirm";
import { hiddenParts, type HiddenParts } from "../shared/conditionBlockEdit";
import type { ValidationIssue } from "./validateDriver";

/**
 * Pure helpers for the Actions editor (ActionsEditor.tsx). Kept out of the
 * component so the quick-action conversion and visible_when handling can be
 * unit-tested without a DOM.
 */

/**
 * Fold a legacy `quick_actions` list into explicit `actions` entries: each
 * command id becomes `{ id, kind: "command" }`, appended in order after any
 * existing actions. Ids already covered by an explicit action are skipped —
 * the runtime gives explicit entries precedence, so converting them again
 * would only create duplicate-id errors.
 */
export function convertQuickActionsToActions(
  actions: DriverActionDef[] | undefined,
  quickActions: string[] | undefined,
): DriverActionDef[] {
  const existing = actions ?? [];
  const seen = new Set(existing.map((a) => a.id));
  const converted: DriverActionDef[] = [];
  for (const id of quickActions ?? []) {
    if (typeof id !== "string" || !id || seen.has(id)) continue;
    seen.add(id);
    converted.push({ id, kind: "command" });
  }
  return [...existing, ...converted];
}

/** An action's own input fields, copied from its command's to start from:
 *  each one's own copy, without what only the command converts. */
export function overrideParams(
  commandParams: Record<string, DriverParamDef> | undefined,
): Record<string, DriverParamDef> {
  const copied: Record<string, DriverParamDef> = structuredClone(commandParams ?? {});
  for (const def of Object.values(copied)) {
    delete def.scale;
    delete def.offset;
    delete def.map;
  }
  return copied;
}

/** The editing mode a visible_when block is in. "always" = no condition. */
export type VisibleWhenMode = "always" | "single" | "any" | "all";

export function visibleWhenMode(
  vw: DriverVisibleWhen | undefined,
): VisibleWhenMode {
  if (!vw || typeof vw !== "object") return "always";
  const rec = vw as Record<string, unknown>;
  // The presence of an any/all key makes it a group. A block with both is
  // shown by its any group; the all group is one of the parts the editor
  // keeps without showing (`hiddenVisibleWhenParts`).
  if ("any" in rec) return "any";
  if ("all" in rec) return "all";
  return "single";
}

/** What a visible_when block holds that the editor does not show, kept as
 *  written on every edit: the ALL group when the block has both (the editor
 *  shows ANY), and a key of the block's own compared beside the group it
 *  shows. The action shows only while every part holds. */
export type HiddenVisibleWhen = HiddenParts;

export function hiddenVisibleWhenParts(
  vw: DriverVisibleWhen | undefined,
): HiddenVisibleWhen {
  const mode = visibleWhenMode(vw);
  if (mode !== "any" && mode !== "all") return { group: null, key: null };
  return hiddenParts(vw, mode);
}

/** What the editor leaves out, said once for the editor and for Validate:
 *  "uses both groups; ..." after "this condition ", or null. */
function hiddenPartsWords(hidden: HiddenVisibleWhen): string | null {
  if (hidden.group) return "uses both groups; the editor shows one.";
  if (hidden.key) return `also compares ${hidden.key} beside its group; the editor shows the group.`;
  return null;
}

const BOTH_HOLD = "The action shows only while both hold.";

/** What the editor says under its picker about the parts it does not show,
 *  or null. */
export function hiddenPartsNote(hidden: HiddenVisibleWhen): string | null {
  const words = hiddenPartsWords(hidden);
  if (words === null) return null;
  const edit = hidden.group ? "Edit the ALL group in the YAML view." : "Edit that comparison in the YAML view.";
  return `This condition ${words} ${BOTH_HOLD} ${edit}`;
}

/** What Validate says about each action whose visibility holds more than
 *  the editor shows (both groups, or a key beside its group): a warning, as
 *  the file is valid; the editor keeps it as written and says so on the card. */
export function hiddenVisibilityIssues(actions: DriverActionDef[] | undefined): ValidationIssue[] {
  return (actions ?? []).flatMap((action): ValidationIssue[] => {
    const words = hiddenPartsWords(hiddenVisibleWhenParts(action?.visible_when));
    if (words === null) return [];
    const id = String(action?.id ?? action?.label ?? "action");
    const message = `Action "${id}": this condition ${words} ${BOTH_HOLD}`;
    return [{ severity: "warning", section: "behavior", field: "actions", message }];
  });
}

/** The conditions list of a visible_when block, whatever its mode. */
export function visibleWhenConditions(
  vw: DriverVisibleWhen | undefined,
): DriverVisibleWhenCondition[] {
  const mode = visibleWhenMode(vw);
  if (mode === "always") return [];
  if (mode === "single") return [vw as DriverVisibleWhenCondition];
  const group = (vw as Record<string, unknown>)[mode];
  return Array.isArray(group) ? (group as DriverVisibleWhenCondition[]) : [];
}

/**
 * Coerce a condition-value text input to the primitive that lands in YAML.
 * State values are flat primitives, so a numeric-looking string almost always
 * means the number (ordering operators compare numerically) and true/false
 * mean the boolean. Anything else stays a string.
 */
export function coerceConditionValue(raw: string): string | number | boolean {
  const trimmed = raw.trim();
  if (trimmed === "true") return true;
  if (trimmed === "false") return false;
  if (/^-?\d+$/.test(trimmed)) return parseInt(trimmed, 10);
  if (/^-?\d+\.\d+$/.test(trimmed)) return parseFloat(trimmed);
  return raw;
}

/** What a button's "Ask before running" shows and writes. The button asks
 *  what the action sets for it, else what its command asks (only false turns
 *  that off), as the server resolves it. */
export interface ButtonConfirm {
  /** The tick: whether the button asks. */
  enabled: boolean;
  /** The action's confirm once the tick changes: with a command that asks,
   *  ticking goes back to its question and unticking writes false. */
  ticked: (checked: boolean) => boolean | undefined;
  /** The action's confirm once its sentence changes: blank goes back to the
   *  command's question, else to the plain one. */
  typed: (text: string) => string | boolean | undefined;
  placeholder: string;
}

export function buttonConfirm(
  own: unknown,
  commands: Record<string, { confirm?: unknown } | undefined>,
  command: string | undefined,
): ButtonConfirm {
  const commandAsks = commandAsksFirst(commands, command);
  return {
    enabled: setsItsOwnConfirm(own) ? asksFirst(own) : commandAsks,
    ticked: (checked) => tickedConfirm(checked, commandAsks),
    typed: (text) => typedConfirm(text, commandAsks),
    placeholder: commandAsks ? "Leave blank to ask what the command asks" : "Leave blank for the generic prompt",
  };
}

function commandAsksFirst(
  commands: Record<string, { confirm?: unknown } | undefined>,
  command: string | undefined,
): boolean {
  return command !== undefined && asksFirst(commands[command]?.confirm);
}

function tickedConfirm(checked: boolean, commandAsks: boolean): boolean | undefined {
  if (commandAsks) return checked ? undefined : false;
  return checked ? true : undefined;
}

function typedConfirm(text: string, commandAsks: boolean): string | boolean | undefined {
  if (text.trim()) return text;
  return commandAsks ? undefined : true;
}
