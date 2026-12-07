/**
 * The plugin page's line naming the required settings the plugin's config
 * leaves unset, which it cannot run without: "Needs: Host, API key", in the
 * labels the settings form shows and its order. The server answers them on
 * each read and save of the config (`missing_required_labels`, from
 * `core/plugin_config.missing_required_fields`). Nothing when none are.
 */
import { useCallback, useState } from "react";
import type { MissingRequired } from "../../api/restClient";
import { PluginWarningLine } from "./PluginWarningLine";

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
  return <PluginWarningLine>{`Needs: ${labels.join(", ")}`}</PluginWarningLine>;
}
