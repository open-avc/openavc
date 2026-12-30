import { useEffect, useRef, useState } from "react";
import type { ThemeDefinition } from "../../api/restClient";
import type { ProjectConfig } from "../../api/types";
import type { ShowAs } from "./automatic/behaviors";
import { usePanelFrame } from "./usePanelFrame";

/**
 * The real panel, in a box, at panel dimensions, scaled to fit the space it is
 * given.
 *
 * A dialog that changes how the panel looks -- the Theme Studio, the project
 * stylesheet editor -- covers the design canvas while it is open, so it has to
 * bring its own view of the panel or the author is editing blind. This is that
 * view (`usePanelFrame` is the frame in it).
 */
export interface PanelPreviewFrameProps {
  /** The project as it stands in the editor, unsaved edits and all. */
  project: ProjectConfig;
  pageId: string | null;
  /** A working-copy theme applied without saving it. Null uses the project's own. */
  inlineTheme?: ThemeDefinition | null;
  /** State the panel should pretend it has, so controls draw with values in them. */
  demoState?: Record<string, unknown>;
  /** A case to show on a panel that can be touched; left out, a still preview. */
  showAs?: ShowAs;
  panelWidth: number;
  panelHeight: number;
  /** The type scale to draw at, in px; left out, the frame's own size decides it. */
  vmin?: number;
  title?: string;
}

export function PanelPreviewFrame({
  project,
  pageId,
  inlineTheme = null,
  demoState,
  showAs,
  panelWidth,
  panelHeight,
  vmin,
  title = "Panel preview",
}: PanelPreviewFrameProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);

  useEffect(() => {
    const update = () => {
      const el = containerRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const padding = 24;
      const sx = (rect.width - padding) / panelWidth;
      const sy = (rect.height - padding) / panelHeight;
      setScale(Math.max(0.05, Math.min(sx, sy, 1)));
    };
    update();
    if (typeof ResizeObserver === "undefined" || !containerRef.current) return;
    const ro = new ResizeObserver(update);
    ro.observe(containerRef.current);
    return () => ro.disconnect();
  }, [panelWidth, panelHeight]);

  const frame = usePanelFrame({ project, pageId, inlineTheme, demoState, showAs }, vmin);

  return (
    <div
      ref={containerRef}
      style={{
        height: "100%",
        width: "100%",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        overflow: "hidden",
        background: "var(--bg-base)",
      }}
    >
      {pageId ? (
        <div
          style={{
            width: panelWidth,
            height: panelHeight,
            transform: `scale(${scale})`,
            transformOrigin: "center center",
            flexShrink: 0,
            borderRadius: 8,
            overflow: "hidden",
            boxShadow: "0 8px 32px rgba(0,0,0,0.5), 0 0 0 1px rgba(255,255,255,0.08)",
          }}
        >
          <iframe
            key={frame.key}
            ref={frame.ref}
            src={frame.src}
            onLoad={frame.onLoad}
            title={title}
            style={{
              width: panelWidth,
              height: panelHeight,
              border: "none",
              background: "var(--bg-base)",
              display: "block",
            }}
          />
        </div>
      ) : (
        <div style={{ color: "var(--text-muted)", fontSize: 13 }}>No page to preview.</div>
      )}
    </div>
  );
}
