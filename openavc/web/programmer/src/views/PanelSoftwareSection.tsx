import { useState } from "react";
import { CheckCircle, XCircle, CloudDownload, Download, Loader } from "lucide-react";
import * as api from "../api/restClient";
import { parseApiError } from "../api/errors";
import { showError, showSuccess } from "../store/toastStore";
import { panelSoftwareDisplay, type PanelSoftwareDisplay } from "./updatesHelpers";
import { cardStyle, primaryBtn, sectionTitle } from "./updatesStyles";

/** When the panel reported its last install attempt, in this browser's own
 *  format; "" when there is no time or it cannot be read. */
function resultTime(at: string): string {
  const when = at ? new Date(at) : null;
  return when && !isNaN(when.getTime()) ? when.toLocaleString() : "";
}

/**
 * Panel software on appliance hardware, on the System Updates page: what the
 * panel runs, a newer version it has found with its Install, and an update
 * waiting on the panel, which the panel installs itself. Draws nothing on a
 * system without panel software.
 */
export function PanelSoftwareSection({ liveState }: { liveState: Record<string, unknown> }) {
  const panelSoftware = panelSoftwareDisplay(liveState);
  if (!panelSoftware) return null;

  return (
    <div style={{ marginBottom: "var(--space-xl)" }}>
      <h3 style={sectionTitle}>Panel Software</h3>
      <div style={cardStyle}>
        <div style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "var(--space-sm) var(--space-xl)", fontSize: "var(--font-size-sm)" }}>
          <span style={{ color: "var(--text-secondary)" }}>Version</span>
          <span style={{ fontWeight: 600 }}>{panelSoftware.version}</span>
          {panelSoftware.available && <>
            <span style={{ color: "var(--text-secondary)" }}>Available</span>
            <span style={{ fontWeight: 600, color: "var(--accent)" }}>{panelSoftware.available}</span>
          </>}
          {panelSoftware.lastResult && <LastResult result={panelSoftware.lastResult} />}
        </div>
        {panelSoftware.pending && (
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-md)", marginTop: "var(--space-md)", paddingTop: "var(--space-md)", borderTop: "1px solid var(--border-color)", fontSize: "var(--font-size-sm)" }}>
            <CloudDownload size={16} style={{ color: "var(--accent)", flexShrink: 0 }} />
            <span>{panelSoftware.pending}</span>
          </div>
        )}
        {panelSoftware.available && <InstallPanelSoftware panelSoftware={panelSoftware} />}
        {panelSoftware.checkError && (
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: "var(--space-md)" }}>
            {panelSoftware.checkError}
          </div>
        )}
      </div>
    </div>
  );
}

/** The "Last update" row: how the panel's last install attempt went, and when. */
function LastResult({ result }: { result: NonNullable<PanelSoftwareDisplay["lastResult"]> }) {
  const at = resultTime(result.at);
  return <>
    <span style={{ color: "var(--text-secondary)" }}>Last update</span>
    <span style={{ display: "flex", alignItems: "flex-start", gap: "var(--space-xs)" }}>
      {result.ok
        ? <CheckCircle size={14} style={{ color: "var(--color-success)", flexShrink: 0, marginTop: 2 }} />
        : <XCircle size={14} style={{ color: "var(--color-error)", flexShrink: 0, marginTop: 2 }} />}
      <span>
        {result.text}
        {at && <span style={{ color: "var(--text-muted)" }}>{" (" + at + ")"}</span>}
      </span>
    </span>
  </>;
}

function InstallPanelSoftware({ panelSoftware }: { panelSoftware: PanelSoftwareDisplay }) {
  const [downloading, setDownloading] = useState(false);

  const install = async () => {
    setDownloading(true);
    try {
      const result = await api.installPanelSoftware();
      if (result.success) showSuccess(result.message ?? "Panel software is ready on this panel.");
      else showError(result.error ?? "Panel software was not installed.");
    } catch (e) {
      showError("Panel software was not installed: " + parseApiError(e));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div style={{ display: "flex", alignItems: "center", gap: "var(--space-md)", marginTop: "var(--space-md)" }}>
      <button style={{ ...primaryBtn, opacity: downloading ? 0.7 : 1 }} onClick={install} disabled={downloading}>
        {downloading ? <Loader size={14} style={{ animation: "spin 1s linear infinite" }} /> : <Download size={14} />}
        <span>{downloading ? "Downloading..." : "Install " + panelSoftware.available}</span>
      </button>
      <span style={{ fontSize: 12, color: "var(--text-muted)" }}>{panelSoftware.whenInstalled}</span>
    </div>
  );
}
