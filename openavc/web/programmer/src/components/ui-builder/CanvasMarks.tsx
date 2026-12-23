/**
 * What the design canvas draws over the page beside its controls' hit boxes:
 * the snap readout, the lines a gesture is stuck to, the box a palette drag
 * will drop, the selection band and the empty page's hint. Each only draws
 * what it is handed.
 */

import type { Placement } from "../../api/types";
import type { useUIBuilderStore } from "../../store/uiBuilderStore";
import type { pageSnap } from "./uiBuilderHelpers";

/** A palette drag over the canvas, as the view keeps it. */
type PaletteDrag = NonNullable<ReturnType<typeof useUIBuilderStore.getState>["paletteDragPreview"]>;

/** The page's snap increment, in words. */
export function SnapReadout({ snap }: { snap: ReturnType<typeof pageSnap> }) {
  return (
    <div
      style={{
        position: "absolute",
        top: 2,
        left: 10,
        fontSize: 10,
        color: "rgba(255,255,255,0.3)",
        pointerEvents: "none",
        zIndex: 2,
        fontFamily: "monospace",
      }}
    >
      {snap.enabled
        ? `snap ${snap.x.toFixed(2)}% × ${snap.y.toFixed(2)}%`
        : "snap off"}
    </div>
  );
}

/** A palette drag over the canvas, where it will land: its box, and the lines
 *  it is stuck to. */
export function PaletteDrop({ drag }: { drag: PaletteDrag }) {
  return (
    <>
      <div
        style={{
          position: "absolute",
          left: `${drag.placement.x}%`,
          top: `${drag.placement.y}%`,
          width: `${drag.placement.w}%`,
          height: `${drag.placement.h}%`,
          opacity: 0.85,
          pointerEvents: "none",
          borderRadius: 8,
          outline: "2px solid var(--accent)",
          outlineOffset: -1,
          background: "var(--bg-elevated)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          color: "var(--text-primary)",
          fontSize: "var(--font-size-sm)",
          fontWeight: 500,
          textTransform: "capitalize",
          zIndex: 95,
        }}
      >
        {drag.label.replace(/_/g, " ")}
      </div>
      <SnapGuides
        guidesX={drag.guidesX}
        guidesY={drag.guidesY}
      />
    </>
  );
}

/** The selection band. */
export function MarqueeBand({ band }: { band: Placement }) {
  return (
    <div
      data-canvas-marquee=""
      style={{
        position: "absolute",
        left: `${band.x}%`,
        top: `${band.y}%`,
        width: `${band.w}%`,
        height: `${band.h}%`,
        border: "1px solid var(--accent)",
        background: "rgba(33, 150, 243, 0.12)",
        pointerEvents: "none",
        zIndex: 90,
      }}
    />
  );
}

/** What an empty page says. */
export function EmptyPageHint() {
  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        color: "var(--text-muted)",
        fontSize: "var(--font-size-lg)",
        pointerEvents: "none",
        gap: "var(--space-sm)",
      }}
    >
      <span>Drag elements from the palette to get started</span>
      <a
        href="https://docs.openavc.com/ui-builder"
        target="_blank"
        rel="noopener noreferrer"
        style={{ color: "var(--accent)", fontSize: "var(--font-size-sm)", pointerEvents: "auto" }}
      >
        Learn about the UI Builder
      </a>
    </div>
  );
}

/**
 * The lines a gesture is currently stuck to. The gesture does the snapping
 * (gestureBoxes.ts); these are its answer, drawn.
 */
export function SnapGuides({ guidesX, guidesY }: { guidesX: number[]; guidesY: number[] }) {
  if (!guidesX.length && !guidesY.length) return null;
  return (
    <div style={{ position: "absolute", inset: 0, pointerEvents: "none", zIndex: 100 }}>
      {guidesX.map((x) => (
        <div
          key={`v-${x}`}
          style={{
            position: "absolute",
            left: `${x}%`,
            top: 0,
            bottom: 0,
            width: 1,
            background: "rgba(33, 150, 243, 0.9)",
          }}
        />
      ))}
      {guidesY.map((y) => (
        <div
          key={`h-${y}`}
          style={{
            position: "absolute",
            top: `${y}%`,
            left: 0,
            right: 0,
            height: 1,
            background: "rgba(33, 150, 243, 0.9)",
          }}
        />
      ))}
    </div>
  );
}
