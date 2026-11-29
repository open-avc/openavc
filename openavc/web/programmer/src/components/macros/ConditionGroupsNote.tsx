/**
 * Beside a macro step's condition or a trigger's guard: the `any` or `all`
 * group it holds, which that condition cannot check (it checks one key,
 * operator and value), and a button that removes it.
 *
 * Such a group comes from a hand edit or the AI assistant; the editor shows
 * nothing of it, and the server fails the step, or skips the trigger, rather
 * than act on part of the condition (`condition_groups`, `conditionGroups`).
 */
import { AlertTriangle } from "lucide-react";
import { conditionGroups, type ConditionGroup } from "../../api/conditionEval";

/** What a condition with a group does where it sits. */
const CONSEQUENCE = {
  step: "which a macro step cannot check, so the step fails when it runs",
  trigger: "which a trigger cannot check, so the trigger does not fire",
} as const;

export type OneKeyPlace = keyof typeof CONSEQUENCE;

/** Groups as a sentence names them: "an 'any' group", "'all' and 'any' groups". */
function groupsWords(groups: ConditionGroup[]): string {
  const quoted = groups.map((name) => `'${name}'`);
  if (quoted.length === 1) return `an ${quoted[0]} group`;
  return `${quoted.slice(0, -1).join(", ")} and ${quoted[quoted.length - 1]} groups`;
}

/** The condition with its groups taken out, everything else kept. */
export function withoutGroups<C extends object>(condition: C): C {
  const { all: _all, any: _any, ...rest } = condition as C & { all?: unknown; any?: unknown };
  return rest as C;
}

export function ConditionGroupsNote({
  condition,
  where,
  onRemove,
}: {
  condition: object;
  where: OneKeyPlace;
  onRemove: () => void;
}) {
  const groups = conditionGroups(condition);
  if (groups.length === 0) return null;
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-sm)",
        padding: "var(--space-xs) var(--space-sm)",
        borderRadius: "var(--border-radius)",
        fontSize: 12,
        color: "#f59e0b",
        background: "rgba(245,158,11,0.08)",
        border: "1px solid rgba(245,158,11,0.2)",
      }}
    >
      <AlertTriangle size={12} style={{ flexShrink: 0 }} />
      <span style={{ flex: 1 }}>
        This condition has {groupsWords(groups)}, {CONSEQUENCE[where]}.
      </span>
      <button
        type="button"
        onClick={onRemove}
        style={{
          flexShrink: 0,
          padding: "2px var(--space-sm)",
          borderRadius: "var(--border-radius)",
          border: "1px solid rgba(245,158,11,0.4)",
          background: "transparent",
          color: "inherit",
          fontSize: 11,
          cursor: "pointer",
        }}
      >
        {groups.length === 1 ? "Remove group" : "Remove groups"}
      </button>
    </div>
  );
}
