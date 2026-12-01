/**
 * The Browse card's Uninstall button for an installed plugin, and which
 * cards get one: a plugin that is part of the system has none.
 */
import { Trash2 } from "lucide-react";
import type { InstalledPlugin } from "../../api/pluginClient";

/** The card's uninstall action, or none for a plugin that is part of the system. */
export function uninstallFor(
  installed: InstalledPlugin | undefined,
  uninstall: (pluginId: string) => void,
): (() => void) | undefined {
  if (!installed || installed.part_of_system) return undefined;
  return () => uninstall(installed.id);
}

export function UninstallIcon({ onUninstall }: { onUninstall?: () => void }) {
  if (!onUninstall) return null;
  return (
    <button
      onClick={onUninstall}
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-xs)",
        padding: "var(--space-xs) var(--space-sm)",
        borderRadius: "var(--border-radius)",
        background: "transparent",
        border: "1px solid var(--border-color)",
        color: "var(--text-muted)",
        fontSize: 11,
        cursor: "pointer",
      }}
      title="Uninstall"
    >
      <Trash2 size={12} />
    </button>
  );
}
