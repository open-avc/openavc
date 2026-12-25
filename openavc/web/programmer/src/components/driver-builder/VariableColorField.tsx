/** A text state variable's color row, on the driver's own variables and on a
 *  child type's. */

import { ColorFormSelect } from "./ColorFormSelect";
import { WHOLE_COLORS, type ColorForm } from "./colorFormChoices";

interface VariableColorFieldProps {
  name: string;
  value: string | undefined;
  onChange: (form: ColorForm | undefined) => void;
}

export function VariableColorField({ name, value, onChange }: VariableColorFieldProps) {
  return (
    <div
      style={{
        marginTop: "var(--space-xs)",
        marginLeft: "var(--space-sm)",
        paddingLeft: "var(--space-sm)",
        borderLeft: "2px solid var(--border-color)",
        display: "grid",
        gridTemplateColumns: "230px 1fr",
        gap: "var(--space-sm)",
        alignItems: "center",
      }}
    >
      <ColorFormSelect
        value={value}
        choices={WHOLE_COLORS}
        onChange={onChange}
        title="Whether this variable holds a color, and how the device writes it"
        testId={`variable-color-${name}`}
      />
      <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
        If the device reports a color here, choose how it writes one. A Color
        Picker on a panel can then show it.
      </div>
    </div>
  );
}
