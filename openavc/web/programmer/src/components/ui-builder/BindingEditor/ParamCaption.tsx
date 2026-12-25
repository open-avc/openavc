/** The line over a parameter's box: its name, its type, whether it has to be
 *  given, and what it is when left out. */

import type { CSSProperties } from "react";
import { RequiredMark } from "../../shared/RequiredMark";
import { valueText } from "../../shared/booleanWords";

interface ParamCaptionProps {
  shown: string;
  param: { type?: string | null; required?: boolean; default?: unknown };
}

const TYPE_TAG: CSSProperties = {
  fontSize: 10, padding: "0 4px", borderRadius: 3,
  background: "var(--bg-hover)", color: "var(--text-muted)",
};

export function ParamCaption({ shown, param }: ParamCaptionProps) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 4, marginBottom: 2 }}>
      <span style={{ fontSize: 11, color: "var(--text-secondary)", fontWeight: 500 }}>{shown}</span>
      {param.type && <span style={TYPE_TAG}>{param.type}</span>}
      {param.required && <RequiredMark />}
      {param.default !== undefined && (
        <span style={{ fontSize: 10, color: "var(--text-muted)" }}>default: {valueText(param.default)}</span>
      )}
    </div>
  );
}
