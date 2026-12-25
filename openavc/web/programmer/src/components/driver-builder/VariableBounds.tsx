/** A number variable's range, step and unit, on the driver's own state
 *  variables and on a child type's. */

import type { CSSProperties } from "react";
import { boundFromText } from "./paramEdits";

interface Bounds {
  type?: string;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
}

interface VariableBoundsProps {
  variable: Bounds;
  onChange: (field: "min" | "max" | "step" | "unit", value: number | string | undefined) => void;
  help: string;
}

const BOX: CSSProperties = { fontSize: "var(--font-size-sm)" };

export function VariableBounds({ variable, onChange, help }: VariableBoundsProps) {
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "100px 100px 100px 100px 1fr",
        gap: "var(--space-sm)",
        alignItems: "center",
      }}
    >
      {(["min", "max"] as const).map((field) => (
        <input
          key={field}
          type="number"
          value={variable[field] ?? ""}
          onChange={(e) => onChange(field, boundFromText(variable, e.target.value))}
          placeholder={field}
          style={BOX}
        />
      ))}
      <input
        type="number"
        value={variable.step ?? ""}
        onChange={(e) => onChange("step", e.target.value === "" ? undefined : parseFloat(e.target.value))}
        placeholder="step"
        style={BOX}
      />
      <input
        value={variable.unit ?? ""}
        onChange={(e) => onChange("unit", e.target.value || undefined)}
        placeholder="unit (dB)"
        style={BOX}
      />
      <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>{help}</div>
    </div>
  );
}
