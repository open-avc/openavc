/**
 * What a plugin's install left unmet: each package it needs that could not
 * be installed, as the server words it (the plugin's outcome record), with a
 * Retry that installs them again when a line is one a retry could change.
 * The plugin's page shows it as a banner, under the one for code that did not
 * load; its Browse card shows the lines, and "Needs attention" for
 * "Installed".
 */
import { useState } from "react";
import { AlertTriangle, CheckCircle, Loader2, RefreshCw } from "lucide-react";
import type { NeedsAttentionLine, PluginInfo } from "../../api/types";
import { parseApiError } from "../../api/errors";
import { usePluginStore } from "../../store/pluginStore";
import { PluginBanner } from "./PluginBanner";
import { PluginDidNotLoad } from "./PluginDidNotLoad";

/** The banners a plugin's outcome record gives its page. `listed` is its
 *  entry in the Installed list, which a Retry reads again. */
export function PluginOutcomeBanners({ info, listed }: { info: PluginInfo; listed: PluginInfo }) {
  return (
    <>
      <PluginDidNotLoad info={info} />
      <PluginNeedsAttention info={listed} />
    </>
  );
}

export function PluginNeedsAttention({ info }: { info: PluginInfo }) {
  if (!info.needs_attention?.length) return null;
  return (
    <PluginBanner tone="warning" title="Needs Attention">
      <div style={{ fontSize: "var(--font-size-sm)", marginBottom: "var(--space-sm)" }}>
        {`"${info.name || info.plugin_id}" is installed, but something it needs is not, so parts of it may not work.`}
      </div>
      <AttentionLines pluginId={info.plugin_id} lines={info.needs_attention} />
    </PluginBanner>
  );
}

export function AttentionLines({ pluginId, lines }: { pluginId: string; lines: NeedsAttentionLine[] }) {
  const retryDependencies = usePluginStore((s) => s.retryDependencies);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const retry = async () => {
    setError(null);
    setBusy(true);
    try {
      await retryDependencies(pluginId);
    } catch (e) {
      setError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ fontSize: "var(--font-size-sm)" }}>
      {lines.map((line) => (
        <div key={line.text} style={{ wordBreak: "break-word", marginBottom: "var(--space-xs)" }}>
          {line.text}
        </div>
      ))}
      {lines.some((line) => line.retry) && (
        <button
          onClick={retry}
          disabled={busy}
          style={{
            display: "flex",
            alignItems: "center",
            gap: "var(--space-xs)",
            marginTop: "var(--space-xs)",
            padding: "var(--space-xs) var(--space-sm)",
            borderRadius: "var(--border-radius)",
            background: "var(--bg-hover)",
            fontSize: "var(--font-size-sm)",
          }}
        >
          {busy ? <Loader2 size={14} style={{ animation: "spin 1s linear infinite" }} /> : <RefreshCw size={14} />}
          Retry
        </button>
      )}
      {error && <div style={{ color: "var(--color-error)", marginTop: "var(--space-xs)" }}>{error}</div>}
    </div>
  );
}

/** The lines on a Browse card; nothing while the card shows an install's
 *  error instead. */
export function BrowseAttention({
  pluginId,
  lines,
  hidden,
}: {
  pluginId: string;
  lines?: NeedsAttentionLine[];
  hidden: boolean;
}) {
  if (hidden || !lines?.length) return null;
  return (
    <div style={{ padding: "var(--space-xs)", background: "rgba(245, 158, 11, 0.12)", borderRadius: 4 }}>
      <AttentionLines pluginId={pluginId} lines={lines} />
    </div>
  );
}

/** A Browse card's mark for the plugin it installed: "Installed", or
 *  "Needs attention" while its install left something unmet. */
export function BrowseInstalledMark({ attention }: { attention?: NeedsAttentionLine[] }) {
  const unmet = !!attention?.length;
  return (
    <span
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-xs)",
        fontSize: "var(--font-size-sm)",
        color: unmet ? "var(--color-warning)" : "var(--color-success)",
      }}
    >
      {unmet ? <AlertTriangle size={14} /> : <CheckCircle size={14} />}
      {unmet ? "Needs attention" : "Installed"}
    </span>
  );
}
