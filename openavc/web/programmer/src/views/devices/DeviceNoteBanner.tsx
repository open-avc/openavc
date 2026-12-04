/**
 * A note at the top of a device's page: the server's sentences, one a line,
 * an optional closing line in the secondary colour, then what the note offers
 * to do (`children`). The device runs; a
 * note says how, so it is drawn as information rather than a warning. Drawn
 * only when there is a sentence to show.
 */
import type { ReactNode } from "react";
import { Info } from "lucide-react";

export function DeviceNoteBanner({
  testId,
  lines,
  footer,
  children,
}: {
  testId: string;
  lines: string[] | undefined;
  footer?: string;
  children?: ReactNode;
}) {
  if (!lines?.length) return null;
  return (
    <div
      data-testid={testId}
      style={{
        padding: "var(--space-sm) var(--space-md)",
        borderRadius: "var(--border-radius)",
        marginBottom: "var(--space-md)",
        background: "var(--bg-surface)",
        border: "1px solid var(--border-color)",
        display: "flex",
        gap: "var(--space-sm)",
        alignItems: "flex-start",
      }}
    >
      <Info size={16} style={{ color: "var(--text-secondary)", flexShrink: 0, marginTop: 2 }} />
      <div style={{ fontSize: "var(--font-size-sm)" }}>
        {lines.map((line) => (
          <div key={line}>{line}</div>
        ))}
        {footer && <div style={{ color: "var(--text-secondary)", marginTop: 2 }}>{footer}</div>}
        {children}
      </div>
    </div>
  );
}
