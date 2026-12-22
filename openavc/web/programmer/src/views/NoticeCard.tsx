/**
 * A notice on the Dashboard about something that happened to this system's
 * files: its title, what it says, anything more, and a Dismiss button when it
 * can be dismissed.
 */
import { useCallback, useState, type ReactNode } from "react";
import { AlertTriangle, X } from "lucide-react";
import { parseApiError } from "../api/errors";
import { showError } from "../store/toastStore";

export interface NoticeCardProps {
  notice: { title: string; body: string; severe: boolean };
  /** Clears the notice on the server. Left out, it cannot be dismissed. */
  dismiss?: () => Promise<unknown>;
  children?: ReactNode;
}

export function NoticeCard({ notice, dismiss, children }: NoticeCardProps) {
  const tone = notice.severe ? "var(--color-error)" : "#f59e0b";
  return (
    <div
      role="status"
      style={{
        background: "var(--bg-surface)",
        border: "1px solid " + tone,
        borderLeft: "3px solid " + tone,
        borderRadius: "var(--border-radius)",
        padding: "var(--space-lg)",
        marginBottom: "var(--space-lg)",
        display: "flex",
        alignItems: "flex-start",
        gap: "var(--space-md)",
      }}
    >
      <AlertTriangle size={18} style={{ color: tone, flexShrink: 0, marginTop: 2 }} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontWeight: 600, fontSize: "var(--font-size-sm)" }}>{notice.title}</div>
        <div style={{ fontSize: 13, color: "var(--text-secondary)", marginTop: 4 }}>
          {notice.body}
        </div>
        {children}
      </div>
      {dismiss && <DismissButton dismiss={dismiss} />}
    </div>
  );
}

function DismissButton({ dismiss }: { dismiss: () => Promise<unknown> }) {
  const [dismissing, setDismissing] = useState(false);
  const onClick = useCallback(() => {
    setDismissing(true);
    dismiss()
      .catch((e) => showError(`Could not dismiss the notice: ${parseApiError(e)}`))
      .finally(() => setDismissing(false));
  }, [dismiss]);
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={dismissing}
      title="Dismiss"
      aria-label="Dismiss"
      style={{
        background: "none",
        border: "none",
        color: "var(--text-muted)",
        cursor: dismissing ? "default" : "pointer",
        padding: 4,
        flexShrink: 0,
      }}
    >
      <X size={15} />
    </button>
  );
}
