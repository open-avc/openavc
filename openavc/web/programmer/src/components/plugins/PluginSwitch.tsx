/**
 * The Installed tab's Enable or Disable for one plugin: Disable while it
 * runs, Enable while it does not. A plugin whose code did not load cannot
 * run, so it is never offered Enable; it is offered Disable while the
 * project turns it on, which its Uninstall waits on.
 */
import { Power, PowerOff } from "lucide-react";
import type { PluginInfo } from "../../api/types";

const button = {
  display: "flex",
  alignItems: "center",
  gap: "var(--space-xs)",
  padding: "var(--space-xs) var(--space-md)",
  borderRadius: "var(--border-radius)",
  fontSize: "var(--font-size-sm)",
} as const;

export function PluginSwitch({
  info,
  onEnable,
  onDisable,
}: {
  info: PluginInfo;
  onEnable: () => void;
  onDisable: () => void;
}) {
  const didNotLoad = info.status === "load_failed";
  const offerDisable = didNotLoad ? !!info.enabled : info.status === "running";
  if (offerDisable) {
    return (
      <button onClick={onDisable} style={{ ...button, background: "var(--bg-hover)" }}>
        <PowerOff size={14} />
        Disable
      </button>
    );
  }
  if (didNotLoad) return null;
  return (
    <button
      onClick={onEnable}
      style={{
        ...button,
        background: "var(--accent-bg)",
        color: "var(--text-on-accent)",
        fontWeight: 500,
      }}
    >
      <Power size={14} />
      Enable
    </button>
  );
}
