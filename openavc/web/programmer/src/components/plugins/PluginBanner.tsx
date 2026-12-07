/**
 * A banner at the top of a plugin's page for a plugin that cannot run as
 * installed: its title beside a warning sign, then what to know and do.
 * `warning` for one the project needs (missing, another platform), `error`
 * for one installed whose code did not load.
 */
import type { ReactNode } from "react";
import { AlertTriangle } from "lucide-react";

const TONES = {
  warning: {
    background: "rgba(245, 158, 11, 0.12)",
    border: "1px solid rgba(245, 158, 11, 0.3)",
    color: "var(--color-warning, #f59e0b)",
  },
  error: {
    background: "rgba(244, 67, 54, 0.12)",
    border: "1px solid rgba(244, 67, 54, 0.3)",
    color: "var(--color-error)",
  },
} as const;

export function PluginBanner({
  tone,
  title,
  children,
}: {
  tone: keyof typeof TONES;
  title: string;
  children: ReactNode;
}) {
  const { color, ...box } = TONES[tone];
  return (
    <div
      style={{
        padding: "var(--space-md)",
        borderRadius: "var(--border-radius)",
        marginBottom: "var(--space-md)",
        ...box,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: "var(--space-sm)",
          fontWeight: 600,
          marginBottom: "var(--space-sm)",
          color,
        }}
      >
        <AlertTriangle size={16} />
        {title}
      </div>
      {children}
    </div>
  );
}
