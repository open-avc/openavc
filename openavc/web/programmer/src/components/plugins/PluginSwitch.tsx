/**
 * The Installed tab's Enable or Disable for one plugin: Disable while it
 * runs, Enable while it does not. A plugin that cannot run here (its code
 * did not load, or it is for another platform) is never offered Enable; it
 * is offered Disable while the project turns it on, which its Uninstall
 * waits on.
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
  incompatible = false,
  onEnable,
  onDisable,
}: {
  info: PluginInfo;
  /** It is for another platform (`isPluginIncompatible`). */
  incompatible?: boolean;
  onEnable: () => void;
  onDisable: () => void;
}) {
  const cannotRun = info.status === "load_failed" || incompatible;
  const offerDisable = cannotRun ? !!info.enabled : info.status === "running";
  if (offerDisable) {
    return (
      <button onClick={onDisable} style={{ ...button, background: "var(--bg-hover)" }}>
        <PowerOff size={14} />
        Disable
      </button>
    );
  }
  if (cannotRun) return null;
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
