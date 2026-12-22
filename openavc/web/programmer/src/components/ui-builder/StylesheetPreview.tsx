/**
 * The right half of the stylesheet editor: the page the author was looking at,
 * drawn by the panel with the stylesheet as typed. "Show as" puts it in a case
 * that is hard to see otherwise (a device away, a macro running). Normal is the
 * still preview; any other case is a panel that can be touched, over the
 * readings as they were when the case was picked.
 */
import { useMemo, useState } from "react";
import type { ProjectConfig } from "../../api/types";
import { useConnectionStore } from "../../store/connectionStore";
import { BEHAVIORS, type ShowAs } from "./automatic/behaviors";
import { stateIn, withActionDevices } from "./automatic/sample";
import { PanelPreviewFrame } from "./PanelPreviewFrame";

/** The cases offered: each one a stylesheet can draw its own way, but a touch,
 *  which a finger on the preview shows. */
const STYLED_CASES = BEHAVIORS.filter((behavior) => behavior.styles && behavior.showAs !== "touch_effects");

/** What the preview draws a case from. */
function caseOf(showAs: ShowAs, project: ProjectConfig) {
  if (showAs === "normal") return { project };
  const devices = (project.devices ?? []).map((device) => device.id);
  return {
    project: withActionDevices(project),
    showAs,
    demoState: stateIn(showAs, useConnectionStore.getState().liveState, devices),
  };
}

interface StylesheetPreviewProps {
  /** The project with the stylesheet as typed. */
  project: ProjectConfig;
  pageId: string | null;
  panelWidth: number;
  panelHeight: number;
}

export function StylesheetPreview({ project, pageId, panelWidth, panelHeight }: StylesheetPreviewProps) {
  const [showAs, setShowAs] = useState<ShowAs>("normal");
  const shown = useMemo(() => caseOf(showAs, project), [showAs, project]);
  return (
    <div style={{ flex: "1 1 45%", minWidth: 0, display: "flex", flexDirection: "column" }}>
      <div
        style={{
          flexShrink: 0,
          padding: "6px 12px",
          fontSize: 11,
          color: "var(--text-muted)",
          borderBottom: "1px solid var(--border-color)",
          background: "var(--bg-base)",
          display: "flex",
          alignItems: "center",
          gap: "var(--space-sm)",
        }}
      >
        <span style={{ flex: 1 }}>
          Live preview:{" "}
          {project.ui.pages.find((p) => p.id === pageId)?.name || pageId || "no page"}
        </span>
        <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
          Show as
          <select value={showAs} onChange={(e) => setShowAs(e.target.value as ShowAs)} style={{ fontSize: 11 }}>
            <option value="normal">Normal</option>
            {STYLED_CASES.map((behavior) => (
              <option key={behavior.showAs} value={behavior.showAs}>{behavior.label}</option>
            ))}
          </select>
        </label>
      </div>
      <div style={{ flex: 1, position: "relative", minHeight: 0 }}>
        <PanelPreviewFrame
          {...shown}
          pageId={pageId}
          panelWidth={panelWidth}
          panelHeight={panelHeight}
          title="Stylesheet preview"
        />
      </div>
    </div>
  );
}
