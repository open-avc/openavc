import type { UIElement } from "../../api/types";

/** What the corner of a hit box says, and the tooltip that explains it. */
export interface CornerTag {
  text: string;
  title: string;
}

const HIDDEN_TAG: CornerTag = {
  text: "hidden",
  title: "Hidden in this layout. It still exists, and other layouts still show it.",
};

const SUBPAGE_CONTAINER_TAG: CornerTag = {
  text: "sub-page container",
  title: "Sub-page Container. It shows its Default Sub-page, or nothing until a Show Sub-page action shows one.",
};

/**
 * The tag for a control the panel draws no box for: one this arrangement
 * hides, or a Sub-page Container, whose box holds only what its sub-page
 * draws. The canvas outlines each, so its edges can be seen and grabbed. A
 * hidden container says hidden.
 */
export function cornerTag(element: UIElement, hidden: boolean): CornerTag | null {
  if (hidden) return HIDDEN_TAG;
  return element.type === "subpage_container" ? SUBPAGE_CONTAINER_TAG : null;
}

const TAG_STYLE: React.CSSProperties = {
  position: "absolute",
  top: 2,
  left: 2,
  padding: "0 4px",
  borderRadius: 3,
  background: "rgba(0,0,0,0.6)",
  color: "var(--text-muted)",
  fontSize: 9,
  fontWeight: 600,
  letterSpacing: "0.02em",
  // Under the resize grips (20), level with the warning badge.
  zIndex: 15,
  lineHeight: 1.6,
  cursor: "help",
  whiteSpace: "nowrap",
};

/** The tag, in the top-left corner of the hit box it is drawn in. */
export function CanvasCornerTag({ tag }: { tag: CornerTag }) {
  return (
    <div title={tag.title} style={TAG_STYLE}>
      {tag.text}
    </div>
  );
}
