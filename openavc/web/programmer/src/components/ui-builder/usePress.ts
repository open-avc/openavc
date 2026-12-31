/** What a press on a control of the canvas selects. */
import { useRef, type MouseEvent } from "react";

/** How far a press can wander and still be let go in the same place. */
const A_PRESS_PX = 4;

export function usePress(id: string, selected: boolean, onSelect: (id: string, shiftKey?: boolean) => void) {
  // Where a press began on one of several that are selected: it moves them
  // all, or, let go in the same place, picks this one out of them.
  const from = useRef<{ x: number; y: number } | null>(null);
  return {
    // Select on the way down so a drag that starts on an unselected element
    // moves that element, not whatever was selected before.
    began: ({ clientX: x, clientY: y, shiftKey }: MouseEvent) => {
      from.current = selected && !shiftKey ? { x, y } : null;
      if (!selected || shiftKey) onSelect(id, shiftKey);
    },
    // Selection happens on the way down, but the click still has to be stopped
    // here: the canvas background clears the selection on click, so letting it
    // bubble deselects the element the press just picked.
    ended: (e: MouseEvent) => {
      e.stopPropagation();
      const at = from.current;
      from.current = null;
      if (at && Math.hypot(e.clientX - at.x, e.clientY - at.y) < A_PRESS_PX) onSelect(id);
    },
  };
}
