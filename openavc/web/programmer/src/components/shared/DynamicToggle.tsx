/** The "$" beside a value: it swaps a fixed value for one read when the action
 *  runs, and back. */

import type { CSSProperties } from "react";
import type { EventToken } from "../ui-builder/BindingEditor/eventTokens";

interface DynamicToggleProps {
  /** Whether the value is read when the action runs. */
  dynamic: boolean;
  /** What the control hands over. Turning "$" on starts with the first, which
   *  is what is wanted there; with none it starts a variable's name. */
  tokens?: EventToken[];
  onChange: (value: string) => void;
}

const toggleStyle = (active: boolean): CSSProperties => ({
  display: "flex",
  alignItems: "center",
  padding: "3px 6px",
  borderRadius: "var(--border-radius)",
  border: `1px solid ${active ? "var(--accent)" : "var(--border-color)"}`,
  background: active ? "rgba(138,180,147,0.15)" : "transparent",
  color: active ? "var(--accent)" : "var(--text-muted)",
  fontSize: 11,
  cursor: "pointer",
  flexShrink: 0,
  fontFamily: "var(--font-mono)",
});

export function DynamicToggle({ dynamic, tokens, onChange }: DynamicToggleProps) {
  const start = tokens?.length ? `$${tokens[0].key}` : "$var.";
  return (
    <button
      type="button"
      onClick={() => onChange(dynamic ? "" : start)}
      title={dynamic ? "Switch to a fixed value" : "Use a dynamic value read from state at runtime"}
      style={toggleStyle(dynamic)}
    >
      $
    </button>
  );
}
