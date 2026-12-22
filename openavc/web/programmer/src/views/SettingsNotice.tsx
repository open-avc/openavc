/**
 * The Dashboard's notice of a settings file (system.json) that could not be
 * read at startup. One that was put right can be dismissed; one that still
 * cannot be read stays until it is corrected.
 */
import { useCallback, useState } from "react";
import { AlertTriangle, X } from "lucide-react";
import * as api from "../api/restClient";
import { parseApiError } from "../api/errors";
import { useConnectionStore } from "../store/connectionStore";
import { showError } from "../store/toastStore";
import { settingsNotice } from "./settingsNoticeCopy";

export function SettingsNotice() {
  const liveState = useConnectionStore((s) => s.liveState);
  const [dismissing, setDismissing] = useState(false);
  const notice = settingsNotice(liveState);

  const dismiss = useCallback(() => {
    setDismissing(true);
    api.dismissSettingsNotice()
      .catch((e) => showError(`Could not dismiss the notice: ${parseApiError(e)}`))
      .finally(() => setDismissing(false));
  }, []);

  if (!notice) return null;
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
        <div style={{ fontSize: 13, color: "var(--text-secondary)", marginTop: 4 }}>{notice.body}</div>
      </div>
      {!notice.severe && (
        <button
          type="button"
          onClick={dismiss}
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
      )}
    </div>
  );
}
