/** What to do when a control shows a device's value and nothing sends the
 *  device a new one: which command to add, and the button that adds it. */

import type { CSSProperties } from "react";

import type { ShownSlot } from "../bindingCapabilities";

interface ReadOnlyValueHintProps {
  /** The control's type: a Color Picker's command is filled in once chosen. */
  type: string;
  slot: ShownSlot;
  onAddCommand: () => void;
}

/** What a Color Picker's command sets, for each half of it. */
const SETS: Record<ShownSlot, string> = { value: "color", brightness: "brightness" };

const HINT: CSSProperties = { fontSize: 11, color: "var(--text-muted)", lineHeight: 1.4, fontStyle: "italic" };
const ADD_BUTTON: CSSProperties = {
  display: "flex", alignItems: "center", justifyContent: "center", gap: 4,
  padding: "5px 10px", borderRadius: "var(--border-radius)", border: "1px dashed var(--border-color)",
  background: "transparent", color: "var(--text-muted)", fontSize: 12, cursor: "pointer",
};

export function ReadOnlyValueHint({ type, slot, onAddCommand }: ReadOnlyValueHintProps) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={HINT}>
        A device value is read-only here. To let this control change the device, add{" "}
        {type === "color_picker"
          ? `the command that sets its ${SETS[slot]}.`
          : <>a command that uses <strong>$value</strong>.</>}
      </div>
      <button onClick={onAddCommand} style={ADD_BUTTON}>+ Add a change command</button>
    </div>
  );
}
