/**
 * The Uninstall control for one installed plugin, on its page in the
 * Installed tab and on its Browse card: the button, its confirm step with the
 * offer to discard the plugin's data, and what stands in its place for a
 * plugin that is part of the system.
 *
 * Whether a plugin may be uninstalled now is the server's rule alone. Each
 * plugin list carries its answer for each installed plugin
 * (`uninstall_refusal`: the server's sentence when it may not), which holds
 * the button back and is what a click on it says. Nothing here decides it.
 */
import { useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import * as api from "../../api/restClient";
import type { PluginDataInfo } from "../../api/pluginClient";
import { parseApiError } from "../../api/errors";
import { usePluginStore } from "../../store/pluginStore";

const MAY_GO = "Removes the plugin files. You can reinstall from Browse.";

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
function PartOfSystem({ why }: { why?: string }) {
  return (
    <span
      title={why}
      style={{ alignSelf: "center", fontSize: "var(--font-size-sm)", color: "var(--text-muted)" }}
    >
      Part of this system
    </span>
  );
}

/** The button on the plugin's page, or the icon alone on its Browse card;
 *  muted, with the server's sentence as its tip, while `refusal` holds it. */
function UninstallButton({
  refusal,
  compact,
  onClick,
}: {
  refusal?: string;
  compact: boolean;
  onClick: () => void;
}) {
  const look = compact
    ? {
        padding: "var(--space-xs) var(--space-sm)",
        borderRadius: "var(--border-radius)",
        background: "transparent",
        border: "1px solid var(--border-color)",
        color: "var(--text-muted)",
        fontSize: 11,
      }
    : {
        ...actionButton,
        background: "var(--bg-hover)",
        color: refusal ? "var(--text-muted)" : "var(--color-error, #dc2626)",
      };
  return (
    <button
      onClick={onClick}
      aria-label="Uninstall"
      title={refusal ?? (compact ? "Uninstall" : MAY_GO)}
      style={{
        ...look,
        display: "flex",
        alignItems: "center",
        gap: "var(--space-xs)",
        cursor: "pointer",
        opacity: refusal ? 0.6 : 1,
      }}
    >
      <Trash2 size={compact ? 12 : 14} />
      {!compact && "Uninstall"}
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
  const uninstallPlugin = usePluginStore((s) => s.uninstallPlugin);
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
      await uninstallPlugin(pluginId, { removeData: discardData });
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
  refusal,
  compact = false,
  onUninstalled,
  onError,
}: {
  pluginId: string;
  /** Named by this system's installer: there is no Uninstall for it. */
  partOfSystem: boolean;
  /** The server's sentence for why the plugin may not be uninstalled now
   *  (the list's `uninstall_refusal`); absent when it may. */
  refusal?: string;
  /** The Browse card's control: the icon alone, and nothing at all for a
   *  plugin that is part of the system. */
  compact?: boolean;
  onUninstalled?: () => void;
  /** The message to show beside the action, or null to clear it. */
  onError: (message: string | null) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  // Whether the message showing is this control's, so it never clears one
  // the screen put there for something else.
  const said = useRef(false);
  const onErrorNow = useRef(onError);
  useEffect(() => {
    onErrorNow.current = onError;
  });
  const say = (message: string | null) => {
    said.current = message !== null;
    onErrorNow.current(message);
  };
  // What it said was about the plugin as it was then: the message goes when
  // the server's answer changes.
  useEffect(() => {
    if (!said.current) return;
    said.current = false;
    onErrorNow.current(null);
  }, [refusal]);

  if (partOfSystem) return compact ? null : <PartOfSystem why={refusal} />;
  if (confirming) {
    return (
      <UninstallConfirm
        pluginId={pluginId}
        onCancel={() => setConfirming(false)}
        onDone={() => {
          setConfirming(false);
          onUninstalled?.();
        }}
        onFailed={(message) => {
          say(message);
          setConfirming(false);
        }}
      />
    );
  }
  return (
    <UninstallButton
      refusal={refusal}
      compact={compact}
      onClick={() => {
        say(refusal ?? null);
        setConfirming(!refusal);
        // A held-back button asks the server again, so a reason that has
        // since gone stops holding it.
        if (refusal) void usePluginStore.getState().refreshInstalled();
      }}
    />
  );
}
