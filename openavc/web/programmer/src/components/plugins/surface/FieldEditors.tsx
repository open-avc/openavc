/**
 * Field-level editors shared by the assignment panels.
 *
 * A key, a dial, a touch zone and an info item all end up editing the same few
 * things — an ordered list of actions, a level meter, a live value's shown
 * decimals, and the colors that follow a condition — so they are written once
 * here and rendered by whichever panel happens to be open.
 */
import { X } from "lucide-react";
import { PROJECT_VALUES } from "../../../api/projectValues.gen";
import { InlineColorPicker } from "../../shared/InlineColorPicker";
import { NumericInput } from "../../shared/NumericInput";
import { VariableKeyPicker } from "../../shared/VariableKeyPicker";
import { ActionPicker } from "../../ui-builder/BindingEditor/ActionPicker";
import type { ProjectConfig } from "../../../api/types";
import { isObject, meterDraws, meterRange } from "./deckReaders";
import { fieldInputStyle, panelHintStyle } from "./styles";
import type { DisplayFeedback, MeterConfig } from "./types";

export function ActionListEditor({
  actions,
  onChange,
  project,
  allowedActions,
  navigateOptions,
  addLabel,
}: {
  actions: Record<string, unknown>[];
  onChange: (actions: Record<string, unknown>[]) => void;
  project: ProjectConfig;
  allowedActions?: string[];
  navigateOptions?: { value: string; label: string }[];
  addLabel: string;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      {actions.map((act, i) => (
        <div
          key={i}
          style={{
            border: "1px solid var(--border-color)",
            borderRadius: "var(--border-radius)",
            padding: "var(--space-sm)",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "var(--space-xs)" }}>
            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>Action {i + 1}</span>
            <button
              onClick={() => onChange(actions.filter((_, j) => j !== i))}
              style={{
                padding: "2px 6px", borderRadius: "var(--border-radius)",
                fontSize: 11, color: "var(--color-error)",
                background: "transparent", border: "1px solid var(--border-color)",
                cursor: "pointer",
              }}
            >
              Remove
            </button>
          </div>
          <ActionPicker
            value={act}
            project={project}
            onChange={(v) => onChange(actions.map((a, j) => (j === i ? v : a)))}
            allowedActions={allowedActions}
            navigateOptions={navigateOptions}
            variablesOnly
          />
        </div>
      ))}
      <button
        onClick={() => onChange([...actions, { action: "" }])}
        style={{
          display: "flex", alignItems: "center", justifyContent: "center", gap: 4,
          padding: "5px 10px", borderRadius: "var(--border-radius)",
          border: "1px dashed var(--border-color)", background: "transparent",
          color: "var(--text-muted)", fontSize: 12, cursor: "pointer",
        }}
      >
        + {addLabel}
      </button>
    </div>
  );
}

/** The range a live value's decimals take: the touch panel's. */
const DECIMALS = PROJECT_VALUES.UIElement.display_decimals;

/**
 * How many decimal places a live value shows, beside its unit: the touch
 * panel's Shown decimals, read the same way by the deck. A device float
 * arrives at full width (an amp's 0.06 A as 0.06000000238418579), so this
 * rounds it; a value that is text is shown as it is. Empty shows the value
 * as reported. `owner` names what is being edited, so a half-typed count
 * never lands on the next key opened.
 */
export function ShownDecimalsField({
  owner,
  value,
  onChange,
}: {
  owner: string;
  value: number | null | undefined;
  onChange: (decimals: number | undefined) => void;
}) {
  return (
    <div style={{ width: 96 }}>
      <label style={panelHintStyle}>Shown decimals</label>
      <NumericInput
        owner={`${owner}/display_decimals`}
        value={value}
        onCommit={onChange}
        allowEmpty
        integer={DECIMALS.integer}
        placeholder="As reported"
        min={DECIMALS.min}
        max={DECIMALS.max}
        step={1}
        style={fieldInputStyle}
      />
    </div>
  );
}

/**
 * A live value's unit and its shown decimals, side by side: what a deck key,
 * a touch strip zone, an info screen item and a dial readout write after the
 * number. `showDecimals` is off where the value is fixed text. Each edit is
 * handed on as the one field it changes.
 */
export function UnitAndDecimalsFields({
  owner,
  unit,
  decimals,
  showDecimals = true,
  onChange,
}: {
  owner: string;
  unit: string | undefined;
  decimals: number | null | undefined;
  showDecimals?: boolean;
  onChange: (patch: { unit?: string; display_decimals?: number }) => void;
}) {
  return (
    <div style={{ display: "flex", gap: "var(--space-sm)" }}>
      <div style={{ width: 80 }}>
        <label style={panelHintStyle}>Unit</label>
        <input
          type="text"
          value={unit ?? ""}
          placeholder="dB, %"
          onChange={(e) => onChange({ unit: e.target.value || undefined })}
          style={fieldInputStyle}
        />
      </div>
      {showDecimals && (
        <ShownDecimalsField
          owner={owner}
          value={decimals}
          onChange={(display_decimals) => onChange({ display_decimals })}
        />
      )}
    </div>
  );
}

// Meter (level bar) fields. A zone's or a dial readout's meter left unset
// draws when the adjust beside it (`bounds`) has both bounds, as on the deck
// (deckReaders), so they get a tri-state; keys are plain on/off.
export function MeterFields({
  meter,
  bounds,
  onChange,
  allowAuto = false,
}: {
  meter: MeterConfig | boolean | undefined;
  bounds?: unknown;
  onChange: (meter: MeterConfig | boolean | undefined) => void;
  allowAuto?: boolean;
}) {
  const autoAvailable = allowAuto && meterDraws(undefined, bounds);
  const on = meter === true || isObject(meter);
  const mode = on ? "on" : meter !== false && allowAuto ? "auto" : "off";
  const cfg: MeterConfig = isObject(meter) ? meter : {};
  // What the deck uses for a bound left empty: the adjust's, else 0 to 100.
  const fallback = (field: "min" | "max") =>
    String(meterRange({ ...cfg, [field]: undefined }, bounds)[field === "min" ? 0 : 1]);
  const update = (patch: Partial<MeterConfig>) => {
    const next = { ...cfg, ...patch };
    (Object.keys(next) as (keyof MeterConfig)[]).forEach((k) => {
      if (next[k] === undefined) delete next[k];
    });
    onChange(next);
  };
  const thresholds = cfg.thresholds ?? [];

  return (
    <div>
      <label style={panelHintStyle}>Level bar (meter)</label>
      <select
        value={mode}
        onChange={(e) => {
          const v = e.target.value;
          onChange(v === "on" ? {} : v === "off" ? (allowAuto ? false : undefined) : undefined);
        }}
        style={fieldInputStyle}
      >
        {allowAuto && (
          <option value="auto">
            {autoAvailable ? "Automatic (from the adjust range)" : "Automatic (needs an adjust range)"}
          </option>
        )}
        <option value="on">On</option>
        <option value="off">Off</option>
      </select>
      {mode === "on" && (
        <div style={{ marginTop: "var(--space-xs)", display: "flex", flexDirection: "column", gap: "var(--space-xs)" }}>
          <div style={{ display: "flex", gap: "var(--space-sm)" }}>
            {(["min", "max"] as const).map((field) => (
              <div key={field} style={{ flex: 1 }}>
                <label style={panelHintStyle}>{field === "min" ? "Min" : "Max"}</label>
                <input
                  type="number"
                  value={cfg[field] ?? ""}
                  placeholder={fallback(field)}
                  onChange={(e) =>
                    update({ [field]: e.target.value === "" ? undefined : Number(e.target.value) })
                  }
                  style={fieldInputStyle}
                />
              </div>
            ))}
            <div>
              <label style={panelHintStyle}>Color</label>
              <InlineColorPicker
                value={cfg.color ?? ""}
                onChange={(c) => update({ color: c || undefined })}
              />
            </div>
          </div>
          {thresholds.map((rule, i) => (
            <div key={i} style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
              <span style={panelHintStyle}>Above</span>
              <input
                type="number"
                value={rule.above ?? ""}
                onChange={(e) =>
                  update({
                    thresholds: thresholds.map((r, j) =>
                      j === i
                        ? { ...r, above: e.target.value === "" ? undefined : Number(e.target.value) }
                        : r
                    ),
                  })
                }
                style={{ ...fieldInputStyle, width: 70 }}
              />
              <InlineColorPicker
                value={rule.color ?? ""}
                onChange={(c) =>
                  update({
                    thresholds: thresholds.map((r, j) =>
                      j === i ? { ...r, color: c || undefined } : r
                    ),
                  })
                }
              />
              <button
                onClick={() =>
                  update({
                    thresholds: thresholds.filter((_, j) => j !== i).length
                      ? thresholds.filter((_, j) => j !== i)
                      : undefined,
                  })
                }
                title="Remove this color rule"
                style={{ color: "var(--text-muted)", cursor: "pointer" }}
              >
                <X size={12} />
              </button>
            </div>
          ))}
          {thresholds.length < 3 && (
            <button
              onClick={() => update({ thresholds: [...thresholds, {}] })}
              style={{
                alignSelf: "flex-start", fontSize: 11, color: "var(--text-muted)",
                border: "1px dashed var(--border-color)", borderRadius: "var(--border-radius)",
                padding: "2px 8px", background: "transparent", cursor: "pointer",
              }}
            >
              + Color above a level
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// Simple conditional styling for zones / info items (the runtime accepts the
// full key-feedback schema; this edits the common active/inactive pair).
export function ZoneFeedbackFields({
  feedback,
  onChange,
}: {
  feedback: DisplayFeedback | undefined;
  onChange: (fb: DisplayFeedback | undefined) => void;
}) {
  const fb = feedback ?? {};
  const update = (patch: Partial<DisplayFeedback>) => {
    const next = { ...fb, ...patch };
    if (!next.key) {
      onChange(undefined);
    } else {
      onChange(next);
    }
  };
  const colorPair = (
    label: string,
    styleKey: "style_active" | "style_inactive"
  ) => (
    <div style={{ display: "flex", alignItems: "center", gap: "var(--space-xs)" }}>
      <span style={panelHintStyle}>{label}</span>
      <InlineColorPicker
        value={fb[styleKey]?.bg_color ?? ""}
        onChange={(c) =>
          update({ [styleKey]: { ...(fb[styleKey] ?? {}), bg_color: c || undefined } })
        }
      />
      <InlineColorPicker
        value={fb[styleKey]?.text_color ?? ""}
        onChange={(c) =>
          update({ [styleKey]: { ...(fb[styleKey] ?? {}), text_color: c || undefined } })
        }
      />
    </div>
  );
  return (
    <div>
      <label style={panelHintStyle}>Colors from state (optional)</label>
      <VariableKeyPicker
        value={fb.key ?? ""}
        onChange={(key) => update({ key: key || undefined })}
        placeholder="Watch a state key..."
      />
      {fb.key && (
        <>
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", marginTop: "var(--space-xs)" }}>
            <span style={{ ...panelHintStyle, whiteSpace: "nowrap" }}>Active when equals</span>
            <input
              type="text"
              value={fb.condition?.equals ?? ""}
              placeholder="any truthy value"
              onChange={(e) =>
                update({
                  condition: e.target.value === "" ? undefined : { equals: e.target.value },
                })
              }
              style={{ ...fieldInputStyle, flex: 1 }}
            />
          </div>
          <div style={{ display: "flex", gap: "var(--space-md)", marginTop: "var(--space-xs)", flexWrap: "wrap" }}>
            {colorPair("Active", "style_active")}
            {colorPair("Inactive", "style_inactive")}
          </div>
          <div style={{ fontSize: 10, color: "var(--text-muted)", marginTop: 2 }}>
            Each pair is background then text.
          </div>
        </>
      )}
    </div>
  );
}
