/**
 * The top of a plugin's page below its header: what the plugin is, its How to
 * Use notes (markdown from PLUGIN_INFO.usage), the error it stopped with, its
 * problem record (what did not work while it ran), and the actions it runs
 * from its own page.
 */
import { AlertTriangle } from "lucide-react";
import type { PluginInfo } from "../../api/types";
import { MarkdownContent } from "../ai/MarkdownContent";
import { ContextActionRenderer } from "./PluginExtensions";

export function PluginAbout({ info }: { info: PluginInfo }) {
  return (
    <>
      {info.description && (
        <p style={{ fontSize: "var(--font-size-sm)", color: "var(--text-secondary)", marginBottom: "var(--space-lg)" }}>
          {info.description}
        </p>
      )}

      {info.usage && (
        <div
          style={{
            marginBottom: "var(--space-lg)",
            padding: "var(--space-md)",
            borderRadius: "var(--border-radius)",
            background: "var(--bg-surface)",
            border: "1px solid var(--border-color)",
          }}
        >
          <h3 style={{ fontSize: "var(--font-size-sm)", fontWeight: 600, marginBottom: "var(--space-sm)", color: "var(--text-secondary)" }}>
            How to Use
          </h3>
          <div style={{ fontSize: "var(--font-size-sm)", color: "var(--text-primary)" }}>
            <MarkdownContent content={info.usage} />
          </div>
        </div>
      )}

      {info.status === "error" && info.error && (
        <div
          style={{
            padding: "var(--space-md)",
            borderRadius: "var(--border-radius)",
            marginBottom: "var(--space-md)",
            background: "rgba(244, 67, 54, 0.12)",
            border: "1px solid rgba(244, 67, 54, 0.3)",
            fontSize: "var(--font-size-sm)",
            color: "var(--color-error)",
          }}
        >
          <strong>Error:</strong> {info.error}
        </div>
      )}

      {Object.entries(info.problems ?? {}).map(([subject, sentence]) => (
        <div
          key={subject}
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
          <span>{sentence}</span>
        </div>
      ))}

      <ContextActionRenderer
        place={{ page: "plugin", pluginId: info.plugin_id }}
        heading="Actions"
        style={{ marginBottom: "var(--space-lg)" }}
      />
    </>
  );
}
