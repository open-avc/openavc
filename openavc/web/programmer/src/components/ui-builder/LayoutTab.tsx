/**
 * One of a page's arrangements in the Builder's toolbar: which way round it is,
 * and whether it is the one being authored.
 *
 * A project a later version saved can hold an orientation this version does not
 * know. It is kept as written and no screen is matched to it, so its tab says
 * that word and draws neither known shape.
 */
import { RectangleHorizontal, RectangleVertical, SquareDashed, type LucideIcon } from "lucide-react";
import type { Layout } from "../../api/types";
import { knownOrientation, type Orientation } from "./pageGeometry";

const SHAPES: Record<Orientation, { label: string; icon: LucideIcon }> = {
  landscape: { label: "Landscape", icon: RectangleHorizontal },
  portrait: { label: "Portrait", icon: RectangleVertical },
};

/** The shape of an orientation, or a dashed square for one this version does not know. */
export function OrientationIcon({ orientation }: { orientation: string }) {
  const known = knownOrientation(orientation);
  const Icon = known ? SHAPES[known].icon : SquareDashed;
  return <Icon size={13} />;
}

function tabTitle({ orientation, primary }: Layout): string {
  const known = knownOrientation(orientation);
  const label = known ? SHAPES[known].label : `"${orientation}"`;
  if (primary) {
    return `${label} is the primary arrangement. Every screen that has no layout of its own falls back to it.`;
  }
  if (!known) return `${label} arrangement. This version of OpenAVC doesn't know that orientation, so no screen shows it.`;
  return `${label} arrangement. It stores only what you move here; everything else follows the primary.`;
}

interface LayoutTabProps {
  layout: Layout;
  active: boolean;
  onSelect: () => void;
}

export function LayoutTab({ layout, active, onSelect }: LayoutTabProps) {
  return (
    <button
      onClick={onSelect}
      style={{
        display: "flex",
        alignItems: "center",
        padding: "3px 5px",
        borderRadius: 3,
        border: "1px solid",
        borderColor: active ? "var(--accent)" : "var(--border-color)",
        background: active ? "var(--accent-dim)" : "transparent",
        color: active ? "var(--accent)" : "var(--text-muted)",
        cursor: "pointer",
      }}
      title={tabTitle(layout)}
    >
      <OrientationIcon orientation={layout.orientation} />
    </button>
  );
}
