import type { UIElement, Placement } from "../../api/types";

interface CanvasElementProps {
  element: UIElement;
  /** Container tree, so a container draws its children inside itself. */
  childrenByParent: Map<string, UIElement[]>;
  /** Where this element sits right now — live during a gesture, stored otherwise. */
  placementFor: (id: string) => Placement;
  selectedIds: string[];
  previewMode: boolean;
  /** Everything each element will draw wrong, already in words, from the shared
   *  page review. One entry per element; several findings arrive joined, because
   *  a control can be starved AND overlapping AND out of its container and
   *  showing only the first would hide the other two behind fixing it. */
  warningsByElement: Map<string, string>;
  lockedIds: Set<string>;
  /** Elements this arrangement hides. The iframe draws nothing for them, so the
   *  hit box is the only thing left to select them by — and un-hide them. */
  hiddenIds: Set<string>;
  /** Non-null while a gesture is in flight, which suppresses the handles. */
  gestureKind: "move" | "resize" | null;
  /** Elements the panel reports as having text an author owns, so a
   *  double-click on one opens the editor and a double-click on anything else
   *  does nothing. Per element, not per type. */
  editableTextIds: Set<string>;
  /** Why an element's words cannot be edited in place, where that is worth
   *  saying. A double-click on one of these explains itself instead of looking
   *  broken; a control with no text at all is not listed and stays silent. */
  textRefusals: Record<string, string>;
  /** The container the live drag would drop into. Lit up so you can see where
   *  a control is about to land before you let go of it. */
  adoptTargetId: string | null;
  onSelect: (id: string, shiftKey?: boolean) => void;
  onGestureStart: (
    elementId: string,
    kind: "move" | "resize",
    direction: string,
    e: React.PointerEvent,
  ) => void;
  onContextMenu: (e: React.MouseEvent, elementId: string) => void;
  onEditText: (elementId: string) => void;
  onRefuseText: (reason: string) => void;
}

export const HANDLE_SIZE = 12;

/** The eight grips, and which edges each one drags. Shared with the master
 *  element's hit box, so a master is grabbed by the same corners as anything
 *  else on the page. */
export const HANDLE_POSITIONS: Record<string, React.CSSProperties> = {
  n: { top: -HANDLE_SIZE / 2, left: "50%", marginLeft: -HANDLE_SIZE / 2, cursor: "ns-resize" },
  s: { bottom: -HANDLE_SIZE / 2, left: "50%", marginLeft: -HANDLE_SIZE / 2, cursor: "ns-resize" },
  e: { right: -HANDLE_SIZE / 2, top: "50%", marginTop: -HANDLE_SIZE / 2, cursor: "ew-resize" },
  w: { left: -HANDLE_SIZE / 2, top: "50%", marginTop: -HANDLE_SIZE / 2, cursor: "ew-resize" },
  ne: { top: -HANDLE_SIZE / 2, right: -HANDLE_SIZE / 2, cursor: "nesw-resize" },
  nw: { top: -HANDLE_SIZE / 2, left: -HANDLE_SIZE / 2, cursor: "nwse-resize" },
  se: { bottom: -HANDLE_SIZE / 2, right: -HANDLE_SIZE / 2, cursor: "nwse-resize" },
  sw: { bottom: -HANDLE_SIZE / 2, left: -HANDLE_SIZE / 2, cursor: "nesw-resize" },
};

/** What the corner of a hit box says, and the tooltip that explains it. */
interface CornerTag {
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

/** The tag for a control the panel draws no box for: one this arrangement
 *  hides, or a Sub-page Container, whose box holds only what its sub-page
 *  draws. Each is outlined on the canvas, so its edges can be seen and
 *  grabbed. A hidden container says hidden. */
function cornerTag(element: UIElement, hidden: boolean): CornerTag | null {
  if (hidden) return HIDDEN_TAG;
  return element.type === "subpage_container" ? SUBPAGE_CONTAINER_TAG : null;
}

/**
 * A transparent hit box sitting on top of the iframe, which paints the real
 * element. This one handles selection, drag, resize, the context menu and the
 * warning badges — and, for a container, hosts its children's hit boxes so the
 * whole tree lines up with what the runtime draws.
 */
export function CanvasElement({
  element,
  childrenByParent,
  placementFor,
  selectedIds,
  previewMode,
  warningsByElement,
  lockedIds,
  hiddenIds,
  gestureKind,
  adoptTargetId,
  editableTextIds,
  textRefusals,
  onSelect,
  onGestureStart,
  onContextMenu,
  onEditText,
  onRefuseText,
}: CanvasElementProps) {
  const box = placementFor(element.id);
  const selected = selectedIds.includes(element.id);
  const multiSelected = selected && selectedIds.length > 1;
  const locked = lockedIds.has(element.id);
  const hidden = hiddenIds.has(element.id);
  const tag = previewMode ? null : cornerTag(element, hidden);
  const isAdoptTarget = adoptTargetId === element.id;
  const children = childrenByParent.get(element.id) ?? [];

  const editable = editableTextIds.has(element.id);

  const handlePointerDown = (e: React.PointerEvent) => {
    if (previewMode || locked || e.button !== 0) return;
    // Select on the way down so a drag that starts on an unselected element
    // moves that element, not whatever was selected before.
    if (!selected) onSelect(element.id, e.shiftKey);
    else if (e.shiftKey) onSelect(element.id, true);
    // The second press of a double-click arms no drag. Without this the text
    // editor opens on top of a live gesture, and a hand tremor between the two
    // clicks commits a real move (and an undo entry) on the way past -- which
    // it does today whenever snapping is off, since the commit only checks
    // that the box CHANGED, not that the pointer travelled.
    if ((editable || textRefusals[element.id]) && e.detail >= 2) return;
    onGestureStart(element.id, "move", "", e);
  };

  const handleDoubleClick = (e: React.MouseEvent) => {
    if (previewMode || locked) return;
    const refusal = textRefusals[element.id];
    if (!editable && !refusal) return;
    e.preventDefault();
    e.stopPropagation();
    if (editable) onEditText(element.id);
    else onRefuseText(refusal);
  };

  // Selection happens on pointer-down, but the click still has to be stopped
  // here — the canvas background clears the selection on click, so letting it
  // bubble deselects the element the pointer-down just picked.
  const handleClick = (e: React.MouseEvent) => {
    if (previewMode) return;
    e.stopPropagation();
  };

  const handleRightClick = (e: React.MouseEvent) => {
    if (previewMode || locked) return;
    e.preventDefault();
    e.stopPropagation();
    if (!selected) onSelect(element.id);
    onContextMenu(e, element.id);
  };

  const warning = warningsByElement.get(element.id) ?? null;

  return (
    <div
      data-canvas-element={element.id}
      onPointerDown={handlePointerDown}
      onClick={handleClick}
      onDoubleClick={handleDoubleClick}
      onContextMenu={handleRightClick}
      style={{
        position: "absolute",
        left: `${box.x}%`,
        top: `${box.y}%`,
        width: `${box.w}%`,
        height: `${box.h}%`,
        outline: isAdoptTarget
          ? "2px dashed var(--accent)"
          : selected && !previewMode
            ? multiSelected
              ? "2px dashed var(--accent)"
              : "2px solid var(--accent)"
            : warning && !previewMode
            ? "1px dashed var(--color-warning)"
            // Nothing is painted here at runtime, so without an outline the
            // element is an invisible rectangle you can still bump into.
            : tag
            ? "1px dashed var(--text-muted)"
            : "none",
        outlineOffset: "1px",
        cursor: previewMode ? "default" : locked ? "not-allowed" : "move",
        zIndex: selected ? 10 : 1,
        // Containers do not clip, here or at runtime: a child nudged past the
        // edge stays visible and gets a badge rather than disappearing.
        overflow: "visible",
        background: isAdoptTarget ? "rgba(33, 150, 243, 0.12)" : "transparent",
      }}
    >
      {/* Children live INSIDE the container's box, because their percentages
          are of it. Nesting the hit boxes is what keeps the overlay honest. */}
      {children.map((child) => (
        <CanvasElement
          key={child.id}
          element={child}
          childrenByParent={childrenByParent}
          placementFor={placementFor}
          selectedIds={selectedIds}
          previewMode={previewMode}
          warningsByElement={warningsByElement}
          lockedIds={lockedIds}
          hiddenIds={hiddenIds}
          gestureKind={gestureKind}
          adoptTargetId={adoptTargetId}
          editableTextIds={editableTextIds}
          textRefusals={textRefusals}
          onSelect={onSelect}
          onGestureStart={onGestureStart}
          onContextMenu={onContextMenu}
          onEditText={onEditText}
          onRefuseText={onRefuseText}
        />
      ))}

      {selected && !previewMode && !locked && !gestureKind && (
        <>
          {Object.entries(HANDLE_POSITIONS).map(([dir, style]) => (
            <div
              key={dir}
              onPointerDown={(e) => onGestureStart(element.id, "resize", dir, e)}
              style={{
                position: "absolute",
                width: HANDLE_SIZE,
                height: HANDLE_SIZE,
                ...style,
                backgroundColor: "var(--accent)",
                border: "1px solid rgba(0,0,0,0.4)",
                borderRadius: 2,
                zIndex: 20,
              }}
            />
          ))}
        </>
      )}

      {/* The badge takes the pointer, or its title can never be read: a tooltip
          on something the mouse cannot reach never appears, and a control that
          says "!" with no way to ask why is worse than no badge. It sits under
          the resize grips (z 15 against their 20) so the corner grip still wins
          the few pixels they share, and a press on it bubbles to the element,
          so grabbing the badge still drags the control. */}
      {warning && !previewMode && (
        <div
          title={warning}
          style={{
            position: "absolute",
            top: 2,
            right: 2,
            width: 14,
            height: 14,
            borderRadius: "50%",
            background: "#ff9800",
            color: "#000",
            fontSize: 10,
            fontWeight: 700,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 15,
            lineHeight: 1,
            cursor: "help",
          }}
        >
          !
        </div>
      )}

      {tag && (
        <div
          title={tag.title}
          style={{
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
            zIndex: 15,
            lineHeight: 1.6,
            cursor: "help",
            whiteSpace: "nowrap",
          }}
        >
          {tag.text}
        </div>
      )}

      {/* Live readout while the element is under the pointer. */}
      {selected && gestureKind && !previewMode && (
        <div
          style={{
            position: "absolute",
            bottom: -20,
            left: "50%",
            transform: "translateX(-50%)",
            padding: "2px 8px",
            borderRadius: 4,
            background: "rgba(0,0,0,0.85)",
            color: "#fff",
            fontSize: 10,
            whiteSpace: "nowrap",
            pointerEvents: "none",
            zIndex: 30,
            fontFamily: "monospace",
          }}
        >
          {box.w.toFixed(1)}&times;{box.h.toFixed(1)}% at {box.x.toFixed(1)},{box.y.toFixed(1)}
        </div>
      )}
    </div>
  );
}
