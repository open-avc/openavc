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
import type { InstalledPlugin, PluginDataInfo } from "../../api/pluginClient";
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

/** The control's two looks: the button on the plugin's page, and the icon
 *  alone on its Browse card. */
const LOOKS = {
  page: {
    tip: MAY_GO,
    icon: 14,
    label: "Uninstall",
    style: { ...actionButton, background: "var(--bg-hover)", color: "var(--color-error, #dc2626)" },
  },
  card: {
    tip: "Uninstall",
    icon: 12,
    label: "",
    style: {
      padding: "var(--space-xs) var(--space-sm)",
      borderRadius: "var(--border-radius)",
      background: "transparent",
      border: "1px solid var(--border-color)",
      color: "var(--text-muted)",
      fontSize: 11,
    },
  },
} as const;

type Look = keyof typeof LOOKS;

const HELD_BACK = { color: "var(--text-muted)", opacity: 0.6 } as const;

/** Muted, with the server's sentence as its tip, while `refusal` holds it. */
function UninstallButton({
  refusal,
  look,
  onClick,
}: {
  refusal?: string;
  look: Look;
  onClick: () => void;
}) {
  const { tip, icon, label, style } = LOOKS[look];
  return (
    <button
      onClick={onClick}
      aria-label="Uninstall"
      title={refusal ?? tip}
      style={{
        ...style,
        ...(refusal ? HELD_BACK : null),
        display: "flex",
        alignItems: "center",
        gap: "var(--space-xs)",
        cursor: "pointer",
      }}
    >
      <Trash2 size={icon} />
      {label}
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

/**
 * How the control says a message beside the action: `say(message)`, or
 * `say(null)` to clear it. It remembers whether the message showing is its
 * own, so it never clears one the screen put there for something else, and
 * takes its own back when the server's answer changes: what it said was
 * about the plugin as it was then.
 */
function useSaid(onError: (message: string | null) => void, refusal: string | undefined) {
  const said = useRef(false);
  const onErrorNow = useRef(onError);
  useEffect(() => {
    onErrorNow.current = onError;
  });
  useEffect(() => {
    if (!said.current) return;
    said.current = false;
    onErrorNow.current(null);
  }, [refusal]);
  return (message: string | null) => {
    said.current = message !== null;
    onErrorNow.current(message);
  };
}

export function PluginUninstall({
  pluginId,
  partOfSystem,
  refusal,
  look = "page",
  onUninstalled,
  onError,
}: {
  pluginId: string;
  /** Named by this system's installer: there is no Uninstall for it. */
  partOfSystem: boolean;
  /** The server's sentence for why the plugin may not be uninstalled now
   *  (the list's `uninstall_refusal`); absent when it may. */
  refusal?: string;
  look?: Look;
  onUninstalled?: () => void;
  /** The message to show beside the action, or null to clear it. */
  onError: (message: string | null) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const say = useSaid(onError, refusal);

  const press = () => {
    if (!refusal) {
      say(null);
      setConfirming(true);
      return;
    }
    // A held-back button says why and asks the server again, so a reason
    // that has since gone stops holding it.
    say(refusal);
    void usePluginStore.getState().refreshInstalled();
  };

  if (partOfSystem) return <PartOfSystem why={refusal} />;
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
  return <UninstallButton refusal={refusal} look={look} onClick={press} />;
}

/** A Browse card's Uninstall for the plugin the card installed: the same
 *  control as an icon. Nothing for a card that installed none, or whose
 *  plugin is part of the system. */
export function CardUninstall({
  installed,
  onError,
}: {
  installed?: InstalledPlugin;
  onError: (message: string | null) => void;
}) {
  if (!installed || installed.part_of_system) return null;
  return (
    <PluginUninstall
      look="card"
      pluginId={installed.id}
      partOfSystem={false}
      refusal={installed.uninstall_refusal}
      onError={onError}
    />
  );
}
