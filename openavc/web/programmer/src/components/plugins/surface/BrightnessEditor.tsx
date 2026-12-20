/**
 * Brightness rules and idle dim for a deck.
 */
import type { ConditionGroup } from "../../shared/ConditionGroupEditor";
import { NumericInput } from "../../shared/NumericInput";
import { RuleList } from "./RuleList";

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

  const setIdleDim = (next: IdleDim | undefined) => {
    if (next) {
      onConfigChange({ ...config, idle_dim: next });
    } else {
      const { idle_dim: _drop, ...rest } = config;
      onConfigChange(rest);
    }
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
      <RuleList
        rules={rules}
        setRules={setRules}
        anyHint="Applies this brightness when any condition is true."
        allHint="Applies this brightness when all conditions are true."
        addLabel="+ Add brightness rule"
        newRule={{ level: 30, when: { key: "", operator: "truthy" } }}
        sets={(rule, update) => (
          <>
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>Set brightness to</span>
            <input
              type="number" min={0} max={100}
              value={rule.level ?? ""}
              onChange={(e) => update({ level: Number(e.target.value) })}
              style={numInputStyle}
            />
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>%</span>
          </>
        )}
      />
    </div>
  );
}
