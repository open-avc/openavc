/**
 * One warning line on a plugin's page: an amber box with the warning sign
 * and a sentence. The problems the plugin met while it ran (`PluginAbout`)
 * and the required settings still unset (`PluginNeeds`) are drawn with it.
 */
import type { ReactNode } from "react";
import { AlertTriangle } from "lucide-react";

export function PluginWarningLine({ children }: { children: ReactNode }) {
  return (
    <div
      role="status"
      style={{
        display: "flex",
        gap: "var(--space-sm)",
        alignItems: "flex-start",
        padding: "var(--space-md)",
        borderRadius: "var(--border-radius)",
        marginBottom: "var(--space-md)",
        background: "rgba(245, 158, 11, 0.12)",
        border: "1px solid rgba(245, 158, 11, 0.3)",
        fontSize: "var(--font-size-sm)",
      }}
    >
      <AlertTriangle size={16} style={{ flexShrink: 0, color: "var(--color-warning, #f59e0b)" }} />
      <span>{children}</span>
    </div>
  );
}
