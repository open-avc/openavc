/**
 * The banner on the page of a plugin that is installed but whose code did not
 * load: why (the server's outcome record for its folder), and what can still
 * be done with it.
 */
import type { PluginInfo } from "../../api/types";
import { PluginBanner } from "./PluginBanner";

export function PluginDidNotLoad({ info }: { info: PluginInfo }) {
  if (info.status !== "load_failed") return null;
  return (
    <PluginBanner tone="error" title="Did Not Load">
      <div style={{ fontSize: "var(--font-size-sm)", marginBottom: "var(--space-sm)" }}>
        {`"${info.name || info.plugin_id}" is installed, but its code did not load, so it cannot run. ` +
          "Update it when a newer version is listed, or uninstall it."}
      </div>
      {info.error && (
        <div
          style={{
            fontSize: "var(--font-size-sm)",
            fontFamily: "var(--font-mono)",
            color: "var(--color-error)",
            whiteSpace: "pre-wrap",
            wordBreak: "break-word",
          }}
        >
          {info.error}
        </div>
      )}
    </PluginBanner>
  );
}
