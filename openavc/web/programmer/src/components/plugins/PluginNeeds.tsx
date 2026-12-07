/**
 * The plugin page's line naming the required settings the plugin's config
 * leaves unset, which it cannot run without: "Needs: Host, API key", in the
 * labels the settings form shows and its order. The server answers them on
 * each read and save of the config (`missing_required_labels`, from
 * `core/plugin_config.missing_required_fields`). Nothing when none are.
 */
import { useCallback, useState } from "react";
import { AlertTriangle } from "lucide-react";
import type { MissingRequired } from "../../api/restClient";

/** The labels the page's line shows, and the function that takes them from
 *  a config read or a save's answer (a save that failed, null, keeps them). */
export function usePluginNeeds(): [string[], (answer: MissingRequired | null) => void] {
  const [needs, setNeeds] = useState<string[]>([]);
  const takeNeeds = useCallback((answer: MissingRequired | null) => {
    if (answer) setNeeds(answer.missing_required_labels ?? []);
  }, []);
  return [needs, takeNeeds];
}

export function PluginNeeds({ labels }: { labels: string[] }) {
  if (labels.length === 0) return null;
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
      <span>{`Needs: ${labels.join(", ")}`}</span>
    </div>
  );
}
