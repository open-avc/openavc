/**
 * The Dashboard's Services section: one line for each service beside the
 * project that is switched on, or off with a reason, with its state and, when
 * it is not running, why, read from its record through `serviceRecords.ts`.
 * Inter-System also says how many peers and shared patterns the project gives
 * it.
 */
import type React from "react";
import type { ISCConfig } from "../api/types";
import {
  serviceLines,
  serviceRecordsIn,
  type ServiceLine,
  type ServiceTone,
} from "../components/shared/serviceRecords";

const TONE_COLOR: Record<ServiceTone, string> = {
  ok: "var(--color-success)",
  attention: "var(--color-warning, #f59e0b)",
  fault: "var(--color-error)",
  off: "var(--text-muted)",
};

const sectionTitle: React.CSSProperties = {
  fontSize: "var(--font-size-sm)",
  color: "var(--text-secondary)",
  textTransform: "uppercase",
  letterSpacing: "0.5px",
  fontWeight: 600,
  marginBottom: "var(--space-md)",
};

const cardStyle: React.CSSProperties = {
  background: "var(--bg-surface)",
  border: "1px solid var(--border-color)",
  borderRadius: "var(--border-radius)",
  padding: 0,
  overflow: "hidden",
};

const quiet: React.CSSProperties = { fontSize: 11, color: "var(--text-muted)", marginTop: 2 };

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function ServiceRow({ line, detail, first }: { line: ServiceLine; detail?: string; first: boolean }) {
  const color = TONE_COLOR[line.tone];
  const since = line.since ? new Date(line.since) : null;
  return (
    <div
      data-service={line.name}
      title={since && !Number.isNaN(since.getTime()) ? `${line.word} since ${since.toLocaleString()}` : undefined}
      style={{
        padding: "var(--space-sm) var(--space-md)",
        borderTop: first ? undefined : "1px solid var(--border-color)",
        fontSize: "var(--font-size-sm)",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
        <span aria-hidden style={{ width: 8, height: 8, borderRadius: "50%", background: color, flexShrink: 0 }} />
        <span style={{ flex: 1, minWidth: 0, fontWeight: 500 }}>{line.label}</span>
        <span style={{ color, fontWeight: 600, flexShrink: 0 }}>{line.word}</span>
      </div>
      {line.reason && <div style={{ ...quiet, color: "var(--text-secondary)" }}>{line.reason}</div>}
      {detail && <div style={quiet}>{detail}</div>}
    </div>
  );
}

export function DashboardServices({ liveState, isc }: {
  liveState: Record<string, unknown>;
  /** The project's Inter-System settings. */
  isc?: ISCConfig;
}) {
  const lines = serviceLines(serviceRecordsIn(liveState));
  if (lines.length === 0) return null;
  const iscDetail = isc
    ? `${plural(isc.peers?.length ?? 0, "manual peer")} · ${plural(isc.shared_state?.length ?? 0, "shared pattern")}`
    : undefined;
  return (
    <div style={{ marginBottom: "var(--space-xl)" }}>
      <h3 style={sectionTitle}>Services</h3>
      <div style={cardStyle}>
        {lines.map((line, i) => (
          <ServiceRow
            key={line.name}
            line={line}
            detail={line.name === "isc" ? iscDetail : undefined}
            first={i === 0}
          />
        ))}
      </div>
    </div>
  );
}
