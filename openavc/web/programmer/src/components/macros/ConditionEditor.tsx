import { useState } from "react";
import { HelpCircle } from "lucide-react";
import type { StepCondition } from "../../api/types";
import { useConnectionStore } from "../../store/connectionStore";
import { useProjectStore } from "../../store/projectStore";
import { VariableKeyPicker } from "../shared/VariableKeyPicker";
import { BooleanOptions } from "../shared/BooleanOptions";
import { valueText } from "../shared/booleanWords";
import { OPERATORS, type Operator } from "../../api/conditionOperators.gen";
import { knownOperator, readsNoValue, referencedKey, writtenOperator } from "../../api/conditionEval";
import { CONDITION_WORDS } from "./operatorChoices";
import { OperatorSelect } from "./OperatorSelect";
import { ComparedWith } from "../shared/ComparedWith";
import { ConditionGroupsNote, withoutGroups, type OneKeyPlace } from "./ConditionGroupsNote";

/** What each operator does, under its words (operatorChoices.ts). */
const OPERATOR_HINTS: Readonly<Record<Operator, string>> = {
  eq: "Matches the value (text ignores case)",
  ne: "Matches a different reported value (text ignores case)",
  gt: "Numeric comparison: value > target",
  lt: "Numeric comparison: value < target",
  gte: "Numeric comparison: value >= target",
  lte: "Numeric comparison: value <= target",
  truthy: "True when the value is not empty, not zero, and not null",
  falsy: "True when the value is empty, zero, false, or null",
};

/** The hint for the operator `op` names, itself or under another spelling. */
function operatorHint(op: unknown): string | undefined {
  const named = knownOperator(op);
  return named === null ? undefined : OPERATOR_HINTS[named];
}

interface ConditionEditorProps {
  condition: StepCondition;
  onChange: (updated: StepCondition) => void;
  /** Offer $trigger.<field> refs as condition keys. Set only where the
   *  condition is evaluated with a firing trigger's context (a macro's
   *  conditional / skip_if), not for wait_until. A trigger's guard has its own
   *  row, which offers the fields its trigger's type hands over. */
  showTriggerContext?: boolean;
  /** Where the condition checks one key (a macro step's): say so of an `any`
   *  or `all` group it holds, and offer to remove it. Left out where a group
   *  is read, as in a control's visibility. */
  checksOneKey?: OneKeyPlace;
}

export function ConditionEditor({
  condition, onChange, showTriggerContext = false, checksOneKey,
}: ConditionEditorProps) {
  const operator = writtenOperator(condition.operator);
  const needsValue = !readsNoValue(operator);
  const [showHelp, setShowHelp] = useState(false);
  const liveValue = useConnectionStore((s) => s.liveState[condition.key]);
  // A value that names a key ($var.wanted) is compared with that key's value.
  const named = needsValue ? referencedKey(condition.value) : null;
  const hint = operatorHint(operator);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-xs)" }}>
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", flexWrap: "wrap" }}>
        <VariableKeyPicker
          value={condition.key}
          onChange={(key) => onChange({ ...condition, key })}
          showDeviceState
          showTriggerContext={showTriggerContext}
          placeholder="State key..."
          style={{ flex: 2, minWidth: 140 }}
        />
        <OperatorSelect
          operator={condition.operator}
          onPick={(operator) => onChange({ ...condition, operator })}
          style={{ ...selectStyle, flex: 1, minWidth: 100 }}
        />
        {needsValue && (
          <ConditionValue condition={condition} onChange={onChange} keepsText={named !== null} />
        )}
        <span
          onClick={() => setShowHelp(!showHelp)}
          style={{ cursor: "pointer", display: "flex", flexShrink: 0 }}
          title="About condition operators"
        >
          <HelpCircle size={14} style={{ color: "var(--text-muted)" }} />
        </span>
      </div>
      {/* Operator hint */}
      {hint && (
        <div style={{ fontSize: 11, color: "var(--text-muted)", paddingLeft: 2 }}>
          {hint}
          {condition.key && liveValue !== undefined && (
            <span style={{ marginLeft: 8, color: "var(--text-secondary)" }}>
              Current value: <strong>{valueText(liveValue)}</strong>
            </span>
          )}
          {named && <ComparedWith stateKey={named} style={{ marginLeft: 8 }} />}
        </div>
      )}
      {/* Expanded help */}
      {showHelp && (
        <div style={{
          padding: "var(--space-sm)", borderRadius: 4, fontSize: 11,
          background: "rgba(138,180,147,0.06)", border: "1px solid rgba(138,180,147,0.15)",
          color: "var(--text-secondary)", lineHeight: 1.5,
        }}>
          {OPERATORS.map((op) => (
            <div key={op} style={{ marginBottom: 2 }}>
              <strong>{CONDITION_WORDS[op]}</strong> &mdash; {OPERATOR_HINTS[op]}
            </div>
          ))}
          <div style={{ marginTop: 4 }}>
            To compare with another key, start the value with $, as in <code>$var.wanted</code>.
          </div>
        </div>
      )}
      {checksOneKey && (
        <ConditionGroupsNote
          condition={condition}
          where={checksOneKey}
          onRemove={() => onChange(withoutGroups(condition))}
        />
      )}
    </div>
  );
}

/** What a condition compares with. When the key is a boolean variable, a
 *  true/false picker instead of a free-text box (matches the trigger editors
 *  and the Set Variable step), unless the value names a key (`keepsText`). */
function ConditionValue({ condition, onChange, keepsText }: {
  condition: StepCondition;
  onChange: (updated: StepCondition) => void;
  keepsText: boolean;
}) {
  const variables = useProjectStore((s) => s.project?.variables) ?? [];
  if (!keepsText && isBooleanVariable(condition.key, variables)) {
    return <BooleanValue condition={condition} onChange={onChange} />;
  }
  return (
    <input
      value={condition.value != null ? String(condition.value) : ""}
      onChange={(e) => onChange({ ...condition, value: typedText(e.target.value) })}
      placeholder="Value"
      style={{ ...inputStyle, flex: 1, minWidth: 80 }}
    />
  );
}

/** Whether `key` is a project variable of type boolean. */
function isBooleanVariable(key: string | undefined, variables: { id: string; type?: string }[]): boolean {
  return !!key?.startsWith("var.") && variables.some((v) => `var.${v.id}` === key && v.type === "boolean");
}

/** A true/false picker for a condition on a boolean variable. */
function BooleanValue({ condition, onChange }: {
  condition: StepCondition;
  onChange: (updated: StepCondition) => void;
}) {
  return (
    <select
      value={condition.value === true ? "true" : condition.value === false ? "false" : ""}
      onChange={(e) => onChange({ ...condition, value: e.target.value === "true" })}
      style={{ ...selectStyle, flex: 1, minWidth: 80 }}
    >
      <option value="">Select...</option>
      <BooleanOptions />
    </select>
  );
}

/** A value box's text as the condition holds it: true or false for those
 *  words, a number for a number, else the text. */
function typedText(text: string): unknown {
  if (text === "true") return true;
  if (text === "false") return false;
  return text !== "" && !isNaN(Number(text)) ? Number(text) : text;
}

const selectStyle: React.CSSProperties = {
  padding: "4px 8px",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  color: "var(--text-primary)",
  fontSize: "var(--font-size-sm)",
};

const inputStyle: React.CSSProperties = {
  padding: "4px 8px",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  color: "var(--text-primary)",
  fontSize: "var(--font-size-sm)",
};
