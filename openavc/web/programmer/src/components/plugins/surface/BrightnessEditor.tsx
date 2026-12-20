/**
 * Brightness rules and idle dim for a deck.
 */
import { ConditionGroupEditor, type ConditionGroup } from "../../shared/ConditionGroupEditor";
import { NumericInput } from "../../shared/NumericInput";
import { ruleNumberStyle } from "./styles";

// The idle dim delay box's floor, in seconds. The deck never dims on a delay
// that is not above 0, and the plugin refuses a save that adds one, so the
// box holds what is typed and writes only a delay at or above this.
const IDLE_DELAY_MIN = 1;

interface BrightnessRule {
  level?: number;
  when?: ConditionGroup;
}

interface IdleDim {
  after_seconds?: number;
  level?: number;
}

const numInputStyle: React.CSSProperties = {
  width: 64, padding: "4px 6px",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-surface)", color: "var(--text-primary)",
  fontSize: "var(--font-size-sm)",
};

/** "Dim when idle": the switch, then the level the deck dims to and the
 *  delay it waits for. */
function IdleDimRow({ owner, idleDim, onChange }: {
  owner: string;
  idleDim: IdleDim | undefined;
  onChange: (next: IdleDim | undefined) => void;
}) {
  return (
    <label style={{
      display: "flex", alignItems: "center", gap: "var(--space-sm)",
      fontSize: "var(--font-size-sm)", color: "var(--text-secondary)",
      marginBottom: "var(--space-sm)", cursor: "pointer", flexWrap: "wrap",
    }}>
      <input
        type="checkbox"
        checked={!!idleDim}
        onChange={(e) =>
          onChange(e.target.checked ? { after_seconds: 300, level: 10 } : undefined)
        }
      />
      Dim when idle
      {idleDim && (
        <span style={{ display: "flex", alignItems: "center", gap: "var(--space-xs)", fontSize: 12 }}>
          to
          <input
            type="number" min={0} max={100}
            value={idleDim.level ?? ""}
            onChange={(e) => onChange({ ...idleDim, level: Number(e.target.value) })}
            style={numInputStyle}
          />
          % after
          <NumericInput
            owner={`${owner}/idle_dim.after_seconds`}
            min={IDLE_DELAY_MIN}
            value={idleDim.after_seconds}
            onCommit={(seconds) => onChange({ ...idleDim, after_seconds: seconds ?? IDLE_DELAY_MIN })}
            style={numInputStyle}
          />
          seconds without input. Any press, turn, or tap wakes it.
        </span>
      )}
    </label>
  );
}

export function BrightnessEditor({
  owner,
  config,
  onConfigChange,
  baseBrightness,
  onBaseBrightnessChange,
}: {
  /** The deck being edited, so a number being typed is never written into
   *  another deck's layout. */
  owner: string;
  config: Record<string, unknown>;
  onConfigChange: (config: Record<string, unknown>) => void;
  // Base level lives in the flat plugin settings (config.brightness). Only
  // passed when editing the main config — a customized deck overrides it
  // via the "This deck's settings" row instead.
  baseBrightness?: number;
  onBaseBrightnessChange?: (value: number | undefined) => void;
}) {
  const rules = (config.auto_brightness as BrightnessRule[] | undefined) ?? [];
  const idleDim = config.idle_dim as IdleDim | undefined;

  const setRules = (next: BrightnessRule[]) => {
    onConfigChange({ ...config, auto_brightness: next });
  };
  const updateRule = (i: number, patch: Partial<BrightnessRule>) =>
    setRules(rules.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const removeRule = (i: number) => setRules(rules.filter((_, j) => j !== i));
  const moveRule = (i: number, dir: -1 | 1) => {
    const j = i + dir;
    if (j < 0 || j >= rules.length) return;
    const next = [...rules];
    [next[i], next[j]] = [next[j], next[i]];
    setRules(next);
  };

  const setIdleDim = (next: IdleDim | undefined) => {
    if (next) {
      onConfigChange({ ...config, idle_dim: next });
    } else {
      const { idle_dim: _drop, ...rest } = config;
      onConfigChange(rest);
    }
  };

  const reorderBtn: React.CSSProperties = {
    padding: "2px 5px", borderRadius: "var(--border-radius)", fontSize: 9,
    color: "var(--text-muted)", background: "transparent",
    border: "1px solid var(--border-color)", cursor: "pointer", lineHeight: 1,
  };

  return (
    <div style={{ maxWidth: 560 }}>
      {/* Base level (flat plugin setting) */}
      {onBaseBrightnessChange && (
        <label
          style={{
            display: "flex", alignItems: "center", gap: "var(--space-sm)",
            fontSize: "var(--font-size-sm)", color: "var(--text-secondary)",
            marginBottom: "var(--space-sm)",
          }}
        >
          Base brightness
          <input
            type="number" min={0} max={100}
            value={baseBrightness ?? ""}
            placeholder="70"
            onChange={(e) =>
              onBaseBrightnessChange(
                e.target.value === ""
                  ? undefined
                  : Math.max(0, Math.min(100, Number(e.target.value)))
              )
            }
            style={numInputStyle}
          />
          <span style={{ fontSize: 12 }}>% applies when no rule below matches.</span>
        </label>
      )}

      <IdleDimRow owner={owner} idleDim={idleDim} onChange={setIdleDim} />

      {/* State-driven rules */}
      <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
        {rules.map((rule, i) => (
          <div
            key={i}
            style={{
              border: "1px solid var(--border-color)",
              borderRadius: "var(--border-radius)",
              padding: "var(--space-sm)",
              display: "flex",
              flexDirection: "column",
              gap: "var(--space-xs)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
              <span style={ruleNumberStyle}>Rule {i + 1}</span>
              <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>Set brightness to</span>
              <input
                type="number" min={0} max={100}
                value={rule.level ?? ""}
                onChange={(e) => updateRule(i, { level: Number(e.target.value) })}
                style={numInputStyle}
              />
              <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>%</span>
              <div style={{ marginLeft: "auto", display: "flex", gap: 4, alignItems: "center" }}>
                {i > 0 && (
                  <button onClick={() => moveRule(i, -1)} title="Move up" style={reorderBtn}>&#9650;</button>
                )}
                {i < rules.length - 1 && (
                  <button onClick={() => moveRule(i, 1)} title="Move down" style={reorderBtn}>&#9660;</button>
                )}
                <button
                  onClick={() => removeRule(i)}
                  title="Remove rule"
                  style={{
                    padding: "2px 6px", borderRadius: "var(--border-radius)", fontSize: 11,
                    color: "var(--color-error)", background: "transparent",
                    border: "1px solid var(--border-color)", cursor: "pointer",
                  }}
                >
                  &times;
                </button>
              </div>
            </div>
            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>when</span>
            <ConditionGroupEditor
              value={rule.when}
              onChange={(when) => updateRule(i, { when })}
              required
              anyHint="Applies this brightness when any condition is true."
              allHint="Applies this brightness when all conditions are true."
            />
          </div>
        ))}
      </div>

      <button
        onClick={() => setRules([...rules, { level: 30, when: { key: "", operator: "truthy" } }])}
        style={{
          marginTop: "var(--space-sm)",
          display: "flex", alignItems: "center", justifyContent: "center", gap: 4,
          padding: "5px 10px", borderRadius: "var(--border-radius)",
          border: "1px dashed var(--border-color)", background: "transparent",
          color: "var(--text-muted)", fontSize: 12, cursor: "pointer",
        }}
      >
        + Add brightness rule
      </button>
    </div>
  );
}
