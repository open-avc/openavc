/**
 * A list of paging or brightness rules and its add button. Each rule shows
 * its number, what it sets, the buttons that move and remove it, then the
 * condition it waits for. A delete warning names a rule by its section and
 * this number ("Page automation, Rule 2"), counted by its place in the list.
 */
import type { ReactNode } from "react";
import { ConditionGroupEditor, type ConditionGroup } from "../../shared/ConditionGroupEditor";

const cardStyle: React.CSSProperties = {
  border: "1px solid var(--border-color)",
  borderRadius: "var(--border-radius)",
  padding: "var(--space-sm)",
  display: "flex",
  flexDirection: "column",
  gap: "var(--space-xs)",
};

const ruleNumberStyle: React.CSSProperties = {
  fontSize: 11,
  fontWeight: 600,
  color: "var(--text-secondary)",
};

const reorderBtn: React.CSSProperties = {
  padding: "2px 5px", borderRadius: "var(--border-radius)", fontSize: 9,
  color: "var(--text-muted)", background: "transparent",
  border: "1px solid var(--border-color)", cursor: "pointer", lineHeight: 1,
};

const removeBtn: React.CSSProperties = {
  padding: "2px 6px", borderRadius: "var(--border-radius)", fontSize: 11,
  color: "var(--color-error)", background: "transparent",
  border: "1px solid var(--border-color)", cursor: "pointer",
};

const addBtn: React.CSSProperties = {
  marginTop: "var(--space-sm)",
  display: "flex", alignItems: "center", justifyContent: "center", gap: 4,
  padding: "5px 10px", borderRadius: "var(--border-radius)",
  border: "1px dashed var(--border-color)", background: "transparent",
  color: "var(--text-muted)", fontSize: 12, cursor: "pointer",
};

/** The edits a rule list takes, each handing the whole new list to
 *  ``setRules``: change one rule, remove it, or move it up or down. */
function ruleListEdits<R extends object>(rules: R[], setRules: (next: R[]) => void) {
  return {
    update: (i: number, patch: Partial<R>) =>
      setRules(rules.map((r, j) => (j === i ? { ...r, ...patch } : r))),
    remove: (i: number) => setRules(rules.filter((_, j) => j !== i)),
    move: (i: number, dir: -1 | 1) => {
      const j = i + dir;
      if (j < 0 || j >= rules.length) return;
      const next = [...rules];
      [next[i], next[j]] = [next[j], next[i]];
      setRules(next);
    },
  };
}

function RuleCard({
  index,
  count,
  when,
  onWhenChange,
  anyHint,
  allHint,
  onMove,
  onRemove,
  children,
}: {
  index: number;
  count: number;
  when: ConditionGroup | undefined;
  onWhenChange: (when: ConditionGroup | undefined) => void;
  anyHint: string;
  allHint: string;
  onMove: (dir: -1 | 1) => void;
  onRemove: () => void;
  /** What the rule sets, shown after its number. */
  children: ReactNode;
}) {
  return (
    <div style={cardStyle}>
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
        <span style={ruleNumberStyle}>Rule {index + 1}</span>
        {children}
        <div style={{ marginLeft: "auto", display: "flex", gap: 4, alignItems: "center" }}>
          {index > 0 && (
            <button onClick={() => onMove(-1)} title="Move up" style={reorderBtn}>&#9650;</button>
          )}
          {index < count - 1 && (
            <button onClick={() => onMove(1)} title="Move down" style={reorderBtn}>&#9660;</button>
          )}
          <button onClick={onRemove} title="Remove rule" style={removeBtn}>&times;</button>
        </div>
      </div>
      <span style={{ fontSize: 11, color: "var(--text-muted)" }}>when</span>
      <ConditionGroupEditor value={when} onChange={onWhenChange} required anyHint={anyHint} allHint={allHint} />
    </div>
  );
}

export function RuleList<R extends { when?: ConditionGroup }>({
  rules,
  setRules,
  anyHint,
  allHint,
  addLabel,
  newRule,
  sets,
}: {
  rules: R[];
  setRules: (next: R[]) => void;
  /** What the condition editor says a rule does under Any and under All. */
  anyHint: string;
  allHint: string;
  /** The add button's words ("+ Add paging rule") and the rule it adds. */
  addLabel: string;
  newRule: R;
  /** What a rule sets, shown after its number, given a way to change it. */
  sets: (rule: R, update: (patch: Partial<R>) => void) => ReactNode;
}) {
  const edits = ruleListEdits(rules, setRules);
  return (
    <>
      <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
        {rules.map((rule, i) => (
          <RuleCard
            key={i}
            index={i}
            count={rules.length}
            when={rule.when}
            onWhenChange={(when) => edits.update(i, { when } as Partial<R>)}
            anyHint={anyHint}
            allHint={allHint}
            onMove={(dir) => edits.move(i, dir)}
            onRemove={() => edits.remove(i)}
          >
            {sets(rule, (patch) => edits.update(i, patch))}
          </RuleCard>
        ))}
      </div>
      <button onClick={() => setRules([...rules, newRule])} style={addBtn}>
        {addLabel}
      </button>
    </>
  );
}
