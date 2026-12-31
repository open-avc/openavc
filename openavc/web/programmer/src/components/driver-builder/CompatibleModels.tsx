/** The equipment a driver in Browse Community is for. */
import type { CommunityDriver, ConfidenceLevel } from "../../api/types";
import { CONFIDENCE_WORDS } from "../shared/confidenceLevels";

export function ModelCount({ count }: { count: number }) {
  if (count === 0) return null;
  return <div style={{ fontSize: "11px", color: "#888" }}>Compatible with {count} {count === 1 ? "model" : "models"}</div>;
}

const confidenceLabel = (c: string) =>
  CONFIDENCE_WORDS[c as ConfidenceLevel] ?? CONFIDENCE_WORDS.untested;
const confidenceColor = (c: string) =>
  c === "full" ? "#10b981" : c === "partial" ? "#f59e0b" : "#94a3b8";

/** The equipment a driver is for, each with how sure that is. */
export function CompatibleModels({ models }: { models: CommunityDriver["compatible_models"] }) {
  if (!models || models.length === 0) return null;
  return (
    <div style={{ marginTop: "var(--space-md)" }}>
      <div style={{ fontSize: "var(--font-size-xs)", color: "var(--text-muted)", marginBottom: 4, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.05em" }}>
        Compatible Devices
      </div>
      {models.map((cm, idx) => (
        <div
          key={idx}
          style={{
            marginTop: idx === 0 ? 0 : "var(--space-sm)",
            padding: "var(--space-sm) var(--space-md)",
            background: "rgba(255,255,255,0.03)",
            borderRadius: "var(--radius)",
            border: "1px solid var(--border-color)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", marginBottom: 4 }}>
            <span style={{ fontSize: "var(--font-size-sm)", fontWeight: 600, color: "#ccc" }}>
              {cm.manufacturer}
            </span>
            <span
              style={{
                padding: "1px 6px",
                borderRadius: "3px",
                fontSize: "10px",
                fontWeight: 500,
                background: `${confidenceColor(cm.confidence)}22`,
                color: confidenceColor(cm.confidence),
                border: `1px solid ${confidenceColor(cm.confidence)}44`,
              }}
            >
              {confidenceLabel(cm.confidence)}
            </span>
          </div>
          <div style={{ fontSize: "12px", color: "var(--text-muted)", lineHeight: 1.5 }}>
            {cm.models.join(", ")}
          </div>
          {cm.notes && (
            <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: 4, fontStyle: "italic" }}>
              {cm.notes}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
