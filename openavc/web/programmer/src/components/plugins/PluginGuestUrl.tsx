/**
 * A plugin's Guest URL under Plugin Details: the address guests reach its
 * guest pages at (views/pluginsView.helpers.ts guestUrlPath), with a copy
 * button. Nothing when it declares no short address, or when its guest
 * addresses were not set up.
 */
import type { PluginInfo } from "../../api/types";
import { guestUrlPath } from "../../views/pluginsView.helpers";
import { CopyButton } from "../shared/CopyButton";

export function PluginGuestUrl({ info }: { info: PluginInfo }) {
  const guestPath = guestUrlPath(info);
  if (!guestPath) return null;
  return (
    <div style={{ marginBottom: "var(--space-md)" }}>
      <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-secondary)", marginBottom: "var(--space-xs)" }}>
        Guest URL
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-xs)" }}>
        <code style={{ fontSize: 12, color: "var(--text-muted)" }}>{guestPath}</code>
        <CopyButton value={`${window.location.origin}${guestPath}`} title="Copy guest URL" />
      </div>
    </div>
  );
}
