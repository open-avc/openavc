import type {
  DriverStateVarDef,
  DriverVisibleWhen,
  DriverVisibleWhenCondition,
} from "../../api/types";
import { readsNoValue, writtenOperator } from "../../api/conditionEval";
import { OperatorSelect } from "../macros/OperatorSelect";
import { onlyWhenSummary } from "./responseBuilderHelpers";

const smallText = { fontSize: "11px", color: "var(--text-muted)" };
const inputText = { fontSize: "var(--font-size-sm)" };

/**
 * A response rule's `only_when:` gate.
 *
 * The single {key, operator, value} condition, which is what the case this
 * exists for needs: a device that keeps reporting a table only one of its modes
 * is actually using. An `any`/`all` group is valid and rarer, so it is shown
 * read-only with a pointer at the YAML view rather than given a nested builder
 * -- the same call the simulator blocks make.
 */
export function OnlyWhenEditor({ value, stateVars, onChange }: {
  value: DriverVisibleWhen | undefined;
  stateVars: Record<string, DriverStateVarDef>;
  onChange: (next: DriverVisibleWhen | undefined) => void;
}) {
  if (value && ("any" in value || "all" in value)) {
    return (
      <div style={{ ...smallText, marginTop: "var(--space-sm)" }}>
        {onlyWhenSummary(value)} Edit grouped conditions in the YAML view.
      </div>
    );
  }
  return (
    <ConditionRow
      condition={(value ?? { key: "" }) as DriverVisibleWhenCondition}
      names={Object.keys(stateVars)}
      onChange={(next) => onChange(next.key ? next : undefined)}
    />
  );
}

/**
 * One condition on one line; with no key there is none. The key defaults to
 * this driver's own state variables because that is what a gate reads: the
 * mode has to be something this driver polls, or the gate sits at whatever it
 * was when the device connected.
 */
function ConditionRow({ condition, names, onChange }: {
  condition: DriverVisibleWhenCondition;
  names: string[];
  onChange: (next: DriverVisibleWhenCondition) => void;
}) {
  const pickOperator = (operator: string) => {
    const next = { ...condition, operator } as DriverVisibleWhenCondition;
    // An operator that compares with nothing drops the value.
    if (readsNoValue(operator)) delete next.value;
    onChange(next);
  };

  return (
    <div
      style={{
        display: "flex",
        gap: "var(--space-sm)",
        alignItems: "center",
        marginTop: "var(--space-sm)",
        flexWrap: "wrap",
      }}
    >
      <label style={{ ...inputText, color: "var(--text-muted)", whiteSpace: "nowrap" }}>Only when</label>
      <input
        list="only-when-state-vars"
        value={condition.key}
        onChange={(e) => onChange({ ...condition, key: e.target.value })}
        placeholder="state variable"
        style={{ ...inputText, width: 150 }}
      />
      <datalist id="only-when-state-vars">
        {names.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
      <OperatorSelect
        operator={condition.operator}
        disabled={!condition.key}
        onPick={pickOperator}
        style={inputText}
      />
      {!readsNoValue(writtenOperator(condition.operator)) && (
        <input
          value={String(condition.value ?? "")}
          disabled={!condition.key}
          onChange={(e) => onChange({ ...condition, value: e.target.value })}
          placeholder="value"
          style={{ ...inputText, width: 90 }}
        />
      )}
      <span style={smallText}>
        Skip this rule unless the condition holds — for a device that keeps
        reporting a table only one of its modes is using. Leave blank to always
        apply.
      </span>
    </div>
  );
}
