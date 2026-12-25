/** One indented row under a state variable that says what its value is: the
 *  control on the left, what it does on the right. */

import type { ReactNode } from "react";

interface VariableMeaningRowProps {
  control: ReactNode;
  help: string;
  /** The help says something is missing. */
  warning?: boolean;
}

export function VariableMeaningRow({ control, help, warning = false }: VariableMeaningRowProps) {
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
      {control}
      <div style={{ fontSize: "11px", color: warning ? "var(--color-warning)" : "var(--text-muted)" }}>
        {help}
      </div>
    </div>
  );
}
