/**
 * ConditionGroupEditor — edits a single state condition or a compound
 * AND (`all`) / OR (`any`) group of conditions, using the shared
 * ConditionEditor for each row.
 *
 * Emits the same shape the panel runtime and the platform condition evaluator
 * understand:
 *   - one condition  -> { key, operator, value? }
 *   - AND of several -> { all: [ ...conditions ] }
 *   - OR of several  -> { any: [ ...conditions ] }
 *   - none           -> undefined  (only when `required` is false)
 *
 * A condition written elsewhere can hold more: both groups, or a key of its
 * own beside a group (every part present holds, `blockHolds` in
 * api/conditionEval.ts). The editor shows the AND group when there are both,
 * keeps what it does not show as written on every edit
 * (shared/conditionBlockEdit.ts), and says it is there.
 *
 * Used by VisibilityProperties (panel element visible_when) and the Stream
 * Deck Surface Configurator (button visible_when + auto_page rules), so a
 * condition behaves and reads identically everywhere.
 */
import type { StepCondition } from "../../api/types";
import { ConditionEditor } from "../macros/ConditionEditor";
import {
  hiddenParts,
  hidesPart,
  withGroupConditions,
  type BlockGroup,
  type HiddenParts,
} from "./conditionBlockEdit";

/** A group, with whatever was written beside it. */
type Grouped = Partial<StepCondition> & { all?: StepCondition[]; any?: StepCondition[] };

export type ConditionGroup =
  | StepCondition
  | (Grouped & { all: StepCondition[] })
  | (Grouped & { any: StepCondition[] });

const NOTHING_HIDDEN: HiddenParts = { group: null, key: null };

/** Normalize any stored condition group into a flat list + mode, and what it
 *  holds that the list does not show. */
export function unpackConditionGroup(
  group: ConditionGroup | undefined
): { conditions: StepCondition[]; mode: BlockGroup; hidden: HiddenParts } {
  if (group && typeof group === "object") {
    const g = group as Grouped;
    if (Array.isArray(g.all)) return { conditions: g.all, mode: "all", hidden: hiddenParts(g, "all") };
    if (Array.isArray(g.any)) return { conditions: g.any, mode: "any", hidden: hiddenParts(g, "any") };
    if (typeof g.key === "string") {
      return {
        conditions: [{ key: g.key, operator: g.operator ?? "eq", value: g.value }],
        mode: "all",
        hidden: NOTHING_HIDDEN,
      };
    }
  }
  return { conditions: [], mode: "all", hidden: NOTHING_HIDDEN };
}

/** Pack a flat list + mode back into the stored condition group shape. */
export function packConditionGroup(
  conditions: StepCondition[],
  mode: BlockGroup
): ConditionGroup | undefined {
  if (conditions.length === 0) return undefined;
  if (conditions.length === 1) return conditions[0];
  return mode === "any" ? { any: conditions } : { all: conditions };
}

const GROUP_WORDS: Record<BlockGroup, string> = { all: "an AND group", any: "an OR group" };

/** What the editor says about the parts it does not show, or null. */
export function hiddenPartsNote(hidden: HiddenParts): string | null {
  const parts = [
    hidden.key !== null ? `checks ${hidden.key}` : null,
    hidden.group !== null ? `has ${GROUP_WORDS[hidden.group]}` : null,
  ].filter((part): part is string => part !== null);
  if (parts.length === 0) return null;
  const them = parts.length > 1 ? "them" : "it";
  return `This condition also ${parts.join(" and ")}, which this editor does not show. Editing here keeps ${them} as written.`;
}

interface ConditionGroupEditorProps {
  value: ConditionGroup | undefined;
  onChange: (value: ConditionGroup | undefined) => void;
  /**
   * When true the editor always keeps at least one condition row and never
   * emits `undefined` (for contexts where the condition is mandatory, e.g. an
   * auto-page rule or an enabled visible_when binding).
   */
  required?: boolean;
  anyHint?: string;
  allHint?: string;
}

export function ConditionGroupEditor({
  value,
  onChange,
  required = false,
  anyHint,
  allHint,
}: ConditionGroupEditorProps) {
  const unpacked = unpackConditionGroup(value);
  const conditions: StepCondition[] =
    unpacked.conditions.length === 0 && required
      ? [{ key: "", operator: "truthy" }]
      : unpacked.conditions;
  const { mode, hidden } = unpacked;
  const note = hiddenPartsNote(hidden);

  const update = (updated: StepCondition[], newMode: BlockGroup = mode) => {
    // With a part the editor does not show, the block stays a group and
    // keeps that part; else one condition is written bare.
    const next = hidesPart(hidden)
      ? withGroupConditions(value, mode, updated, newMode)
      : packConditionGroup(updated, newMode);
    onChange(next ?? (required ? { key: "", operator: "truthy" } : undefined));
  };

  // The last shown row goes too when a part the editor does not show stays.
  const canRemove = conditions.length > 1 || !required || hidesPart(hidden);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      {conditions.map((cond, i) => (
        <div key={i} style={{ display: "flex", alignItems: "center", gap: "var(--space-xs)" }}>
          <div style={{ flex: 1 }}>
            <ConditionEditor
              condition={cond}
              onChange={(updated) => {
                const next = [...conditions];
                next[i] = updated;
                update(next);
              }}
            />
          </div>
          {canRemove && (
            <button
              onClick={() => update(conditions.filter((_, j) => j !== i))}
              style={removeBtnStyle}
              title="Remove condition"
            >
              &times;
            </button>
          )}
        </div>
      ))}
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <button
          onClick={() => update([...conditions, { key: "", operator: "truthy" }])}
          style={addBtnStyle}
        >
          + Add condition
        </button>
        {conditions.length > 1 && (
          <div style={{ display: "flex", gap: 2, fontSize: 11 }}>
            {(["all", "any"] as const).map((m) => (
              <button
                key={m}
                onClick={() => update(conditions, m)}
                disabled={m === hidden.group}
                style={{
                  padding: "2px 8px",
                  borderRadius: 3,
                  fontSize: 11,
                  cursor: m === hidden.group ? "not-allowed" : "pointer",
                  border: "1px solid var(--border-color)",
                  background: mode === m ? "var(--accent-dim)" : "transparent",
                  color: mode === m ? "var(--accent)" : "var(--text-muted)",
                  fontWeight: mode === m ? 600 : 400,
                }}
              >
                {m === "all" ? "AND" : "OR"}
              </button>
            ))}
          </div>
        )}
      </div>
      {conditions.length > 1 && (anyHint || allHint) && (
        <div style={{ fontSize: 11, color: "var(--text-muted)", fontStyle: "italic" }}>
          {mode === "any" ? anyHint : allHint}
        </div>
      )}
      {note && <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{note}</div>}
    </div>
  );
}

const removeBtnStyle: React.CSSProperties = {
  padding: "2px 6px",
  borderRadius: "var(--border-radius)",
  fontSize: 11,
  color: "var(--color-error)",
  background: "transparent",
  border: "1px solid var(--border-color)",
  cursor: "pointer",
  flexShrink: 0,
};

const addBtnStyle: React.CSSProperties = {
  padding: "3px 10px",
  borderRadius: "var(--border-radius)",
  border: "1px dashed var(--border-color)",
  background: "transparent",
  color: "var(--text-muted)",
  fontSize: 12,
  cursor: "pointer",
};
