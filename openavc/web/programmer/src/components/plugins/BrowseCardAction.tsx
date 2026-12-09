/**
 * The action at the foot of a Browse card: Install for a plugin that is not
 * installed, or, for the one this card installed, its Update or what stands in
 * for it. Whether a plugin runs on this system, and which update it has, are
 * the server's answers (`not_for_this_system`, `GET /api/plugins/updates`).
 */
import type { CSSProperties } from "react";
import { AlertTriangle, ArrowUpCircle, Download, Loader2 } from "lucide-react";
import type { CatalogPlugin } from "../../api/restClient";
import type { NeedsAttentionLine } from "../../api/types";
import { installable, type CatalogUpdate } from "../shared/catalogUpdates";
import { BrowseInstalledMark } from "./PluginNeedsAttention";

/** A line in place of a button: an icon and a few words. */
const statusLine: CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "var(--space-xs)",
  fontSize: "var(--font-size-sm)",
  color: "var(--text-muted)",
};

/** The same line, centred over the Install button. */
const overInstall: CSSProperties = {
  ...statusLine,
  justifyContent: "center",
  marginBottom: "var(--space-xs)",
  textAlign: "center",
};

const spinning: CSSProperties = { animation: "spin 1s linear infinite" };

/** What an installed card says of its plugin: Update while one can be
 *  installed, else why it cannot, else whether its code loaded. */
export function InstalledStatus({
  update,
  installing,
  loadError,
  attention,
  onUpdate,
}: {
  update?: CatalogUpdate;
  installing: boolean;
  /** Why its code did not load; absent when it loaded. */
  loadError?: string;
  attention?: NeedsAttentionLine[];
  onUpdate: () => void;
}) {
  if (installing) {
    return (
      <span style={statusLine}>
        <Loader2 size={14} style={spinning} />
        Updating...
      </span>
    );
  }
  if (update) return <UpdateStatus update={update} onUpdate={onUpdate} />;
  if (loadError) {
    return (
      <span title={loadError} style={{ ...statusLine, color: "var(--color-error)" }}>
        <AlertTriangle size={14} />
        Did not load
      </span>
    );
  }
  return <BrowseInstalledMark attention={attention} />;
}

function UpdateStatus({ update, onUpdate }: { update: CatalogUpdate; onUpdate: () => void }) {
  if (installable(update)) {
    return (
      <button
        onClick={onUpdate}
        style={{
          ...statusLine,
          padding: "var(--space-xs) var(--space-sm)",
          borderRadius: "var(--border-radius)",
          background: "var(--accent-bg)",
          border: "none",
          color: "var(--text-on-accent)",
          fontWeight: 500,
          cursor: "pointer",
        }}
      >
        <ArrowUpCircle size={14} />
        Update
      </button>
    );
  }
  if (update.notForThisSystem) {
    return (
      <span title={update.notForThisSystem} style={statusLine}>
        <AlertTriangle size={14} />
        v{update.version} does not run on this system
      </span>
    );
  }
  return (
    <span
      title={`v${update.version} needs OpenAVC ${update.blockedBy} or later. Update OpenAVC first.`}
      style={statusLine}
    >
      <AlertTriangle size={14} />
      Needs OpenAVC v{update.blockedBy}
    </span>
  );
}

/** Install, off for a plugin that does not run on this system or that needs
 *  a newer OpenAVC, with why above it. */
export function InstallAction({
  plugin,
  installing,
  installNeedsPlatform,
  onInstall,
}: {
  plugin: CatalogPlugin;
  installing: boolean;
  /** The OpenAVC release this plugin needs, when this system is older. "" = installable. */
  installNeedsPlatform: string;
  onInstall: () => void;
}) {
  const notForThisSystem = plugin.not_for_this_system;
  const blocked = !!notForThisSystem || !!installNeedsPlatform;
  return (
    <>
      <WhyNotInstallable notForThisSystem={notForThisSystem} installNeedsPlatform={installNeedsPlatform} />
      <InstallButton
        installing={installing}
        off={installing || blocked}
        title={!notForThisSystem && installNeedsPlatform ? `This plugin needs OpenAVC ${installNeedsPlatform} or later.` : undefined}
        onInstall={onInstall}
      />
    </>
  );
}

function InstallButton({
  installing,
  off,
  title,
  onInstall,
}: {
  installing: boolean;
  off: boolean;
  title?: string;
  onInstall: () => void;
}) {
  return (
    <button
      onClick={onInstall}
      disabled={off}
      title={title}
      style={{
        ...statusLine,
        justifyContent: "center",
        width: "100%",
        padding: "var(--space-sm)",
        borderRadius: "var(--border-radius)",
        background: off ? "var(--bg-hover)" : "var(--accent-bg)",
        color: off ? "var(--text-muted)" : "var(--text-on-accent)",
        fontWeight: 500,
        cursor: off ? "default" : "pointer",
        opacity: installing ? 0.7 : 1,
      }}
    >
      {installing ? <Loader2 size={14} style={spinning} /> : <Download size={14} />}
      {installing ? "Installing..." : "Install"}
    </button>
  );
}

function WhyNotInstallable({
  notForThisSystem,
  installNeedsPlatform,
}: {
  notForThisSystem?: string;
  installNeedsPlatform: string;
}) {
  if (notForThisSystem) {
    return (
      <span data-testid="not-for-this-system" style={overInstall}>
        <AlertTriangle size={14} style={{ flexShrink: 0 }} />
        {notForThisSystem}
      </span>
    );
  }
  if (!installNeedsPlatform) return null;
  return (
    <span
      title={`This plugin needs OpenAVC ${installNeedsPlatform} or later. Update OpenAVC first, then install it.`}
      style={overInstall}
    >
      <AlertTriangle size={14} />
      Needs OpenAVC v{installNeedsPlatform}
    </span>
  );
}
