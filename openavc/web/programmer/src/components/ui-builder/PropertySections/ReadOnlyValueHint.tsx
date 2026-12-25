/** What to do when a control shows a device's value and nothing sends the
 *  device a new one: which command to add, and the button that adds it. */

import type { CSSProperties } from "react";

interface ReadOnlyValueHintProps {
  /** The control's type: a Color Picker's command is filled in once chosen. */
  type: string;
  onAddCommand: () => void;
}

const HINT: CSSProperties = { fontSize: 11, color: "var(--text-muted)", lineHeight: 1.4, fontStyle: "italic" };
const ADD_BUTTON: CSSProperties = {
  display: "flex", alignItems: "center", justifyContent: "center", gap: 4,
  padding: "5px 10px", borderRadius: "var(--border-radius)", border: "1px dashed var(--border-color)",
  background: "transparent", color: "var(--text-muted)", fontSize: 12, cursor: "pointer",
};

export function ReadOnlyValueHint({ type, onAddCommand }: ReadOnlyValueHintProps) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={HINT}>
        A device value is read-only here. To let this control change the device, add{" "}
        {type === "color_picker"
          ? "the command that sets its color."
          : <>a command that uses <strong>$value</strong>.</>}
      </div>
      <button onClick={onAddCommand} style={ADD_BUTTON}>+ Add a change command</button>
    </div>
  );
}
