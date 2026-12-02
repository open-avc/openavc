/**
 * The Installed tab's Uninstall control for one plugin: the button, its
 * confirm step with the offer to discard the plugin's data, and what stands
 * in its place for a plugin that is part of the system.
 */
import { useEffect, useState } from "react";
import { Trash2 } from "lucide-react";
import * as api from "../../api/restClient";
import type { PluginDataInfo } from "../../api/pluginClient";
import { parseApiError } from "../../api/errors";

const DISABLE_FIRST = "Disable the plugin before uninstalling.";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

const actionButton = {
  padding: "var(--space-xs) var(--space-md)",
  borderRadius: "var(--border-radius)",
  fontSize: "var(--font-size-sm)",
} as const;

/** A plugin the system's installer named: it stays installed. */
function PartOfSystem() {
  return (
    <span
      title="This plugin is part of this system and cannot be uninstalled. Disable it to stop it."
      style={{ alignSelf: "center", fontSize: "var(--font-size-sm)", color: "var(--text-muted)" }}
    >
      Part of this system
    </span>
  );
}

function UninstallButton({ isRunning, onClick }: { isRunning: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      title={isRunning ? DISABLE_FIRST : "Removes the plugin files. You can reinstall from Browse."}
      style={{
        ...actionButton,
        display: "flex",
        alignItems: "center",
        gap: "var(--space-xs)",
        background: "var(--bg-hover)",
        color: isRunning ? "var(--text-muted)" : "var(--color-error, #dc2626)",
        cursor: "pointer",
        opacity: isRunning ? 0.6 : 1,
      }}
    >
      <Trash2 size={14} /> Uninstall
    </button>
  );
}

/** "Also discard X MB of plugin data", offered only when there is some. */
function DiscardData({
  dataInfo,
  checked,
  onChange,
}: {
  dataInfo: PluginDataInfo | null;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  if (!dataInfo?.exists || dataInfo.size_bytes <= 0) return null;
  return (
    <label
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-xs)",
        fontSize: "var(--font-size-sm)",
        color: "var(--text-muted)",
        cursor: "pointer",
      }}
    >
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      Also discard {formatBytes(dataInfo.size_bytes)} of plugin data
    </label>
  );
}

function UninstallConfirm({
  pluginId,
  onDone,
  onFailed,
  onCancel,
}: {
  pluginId: string;
  onDone: () => void;
  onFailed: (message: string) => void;
  onCancel: () => void;
}) {
  const [dataInfo, setDataInfo] = useState<PluginDataInfo | null>(null);
  const [discardData, setDiscardData] = useState(false);

  // The size of the plugin's data, so the offer to discard it names a real
  // number. Best-effort: when the lookup fails the checkbox is not shown.
  useEffect(() => {
    let cancelled = false;
    api
      .getPluginDataInfo(pluginId)
      .then((info) => {
        if (!cancelled) setDataInfo(info);
      })
      .catch(() => {
        if (!cancelled) setDataInfo(null);
      });
    return () => {
      cancelled = true;
    };
  }, [pluginId]);

  const uninstall = async () => {
    try {
      await api.uninstallPlugin(pluginId, { removeData: discardData });
      onDone();
    } catch (e) {
      onFailed(parseApiError(e));
    }
  };

  return (
    <div
      style={{ display: "flex", flexDirection: "column", gap: "var(--space-xs)", alignItems: "flex-end" }}
    >
      <span style={{ fontSize: "var(--font-size-sm)", color: "var(--color-error)" }}>
        Uninstall this plugin?
      </span>
      <DiscardData dataInfo={dataInfo} checked={discardData} onChange={setDiscardData} />
      <div style={{ display: "flex", gap: "var(--space-sm)" }}>
        <button
          onClick={uninstall}
          style={{ ...actionButton, background: "var(--color-error, #dc2626)", color: "#fff" }}
        >
          Yes, Uninstall
        </button>
        <button onClick={onCancel} style={{ ...actionButton, background: "var(--bg-hover)" }}>
          Cancel
        </button>
      </div>
    </div>
  );
}

export function PluginUninstall({
  pluginId,
  partOfSystem,
  isRunning,
  onUninstalled,
  onError,
}: {
  pluginId: string;
  /** Named by this system's installer: there is no Uninstall for it. */
  partOfSystem: boolean;
  isRunning: boolean;
  onUninstalled: () => void;
  /** The message to show beside the action, or null to clear it. */
  onError: (message: string | null) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  // What the last attempt said was about the plugin as it was then: the
  // message goes when the plugin stops or starts.
  useEffect(() => onError(null), [isRunning, onError]);

  if (partOfSystem) return <PartOfSystem />;
  if (confirming) {
    return (
      <UninstallConfirm
        pluginId={pluginId}
        onCancel={() => setConfirming(false)}
        onDone={() => {
          setConfirming(false);
          onUninstalled();
        }}
        onFailed={(message) => {
          onError(message);
          setConfirming(false);
        }}
      />
    );
  }
  return (
    <UninstallButton
      isRunning={isRunning}
      onClick={() => {
        onError(isRunning ? DISABLE_FIRST : null);
        setConfirming(!isRunning);
      }}
    />
  );
}
