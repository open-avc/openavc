/**
 * The line under a plugin's name on its page: its version, author and
 * category, and the catalog it was installed from, which is the only catalog
 * its updates come from.
 */
import type { PluginInfo } from "../../api/types";

const CATEGORY_LABELS: Record<string, string> = {
  control_surface: "Control Surface",
  integration: "Integration",
  sensor: "Sensor",
  utility: "Utility",
};

/** "v1.2.0 by Acme · Utility · Community catalog", each part only when known. */
export function pluginSubtitle(
  info: Pick<PluginInfo, "version" | "author" | "category">,
  catalogName?: string,
): string {
  const parts: string[] = [];
  const version = info.version ? `v${info.version}` : "";
  const author = info.author ? `by ${info.author}` : "";
  const who = [version, author].filter(Boolean).join(" ");
  if (who) parts.push(who);
  if (info.category) parts.push(CATEGORY_LABELS[info.category] ?? info.category);
  if (catalogName) parts.push(`${catalogName} catalog`);
  return parts.join(" · ");
}

export function PluginSubtitle({
  info,
  catalogName,
}: {
  info: Pick<PluginInfo, "version" | "author" | "category">;
  /** The name of the catalog the plugin was installed from, when it has one. */
  catalogName?: string;
}) {
  return (
    <div style={{ fontSize: "var(--font-size-sm)", color: "var(--text-muted)" }}>
      {pluginSubtitle(info, catalogName)}
    </div>
  );
}
