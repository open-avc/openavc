/**
 * Adding a control from the palette, or a collection from its tab: dragged in,
 * the gesture from the drag library's start to its drop or cancel, or, for a
 * control, clicked (`add`). What each is while it is dragged is dragged.ts.
 *
 * The preview follows the REAL pointer, from a native listener, never the
 * drag library's delta: the delta folds in scroll compensation, so when the
 * palette list scrolled during a drag, start + delta drifted from the cursor
 * by exactly the scroll, and the footprint and the landing drifted with it.
 * Alt is tracked from the window because a drop only learns about it at the
 * drag's start; a mid-drag Alt press redraws the preview without waiting for
 * the pointer to move. The tracker registers before that redraw, so the redraw
 * sees the new state.
 *
 * Only what comes in drags through the library: moving a control already on the
 * canvas is a pointer gesture the canvas owns. Where a control lands, dropped
 * or clicked, is paletteDrop.ts; making it there is the page's (`onAdd`,
 * `onAddCollection`).
 */
import { useCallback, useEffect, useRef } from "react";
import {
  PointerSensor,
  pointerWithin,
  useSensor,
  useSensors,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import type { Placement, UIPage } from "../../api/types";
import type { PluginExtension } from "../../api/pluginClient";
import type { CollectionSummary } from "../../api/collectionsClient";
import { defaultElementSize } from "../../components/ui-builder/uiBuilderHelpers";
import type { CollectionSpot } from "../../store/collectionsStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { draggedFrom, type DragData, type Dragged } from "./dragged";
import {
  canvasRect,
  clickLanding,
  dropLanding,
  landingAt,
  pointerInside,
  previewAt,
  type Landing,
  type Point,
  type Size,
} from "./paletteDrop";

/** What the gesture remembers between the library's calls. */
interface Drag {
  start: Point | null;
  /** What is being dragged in, while it is. */
  what: Dragged | null;
  /** The box it will land at in screen pixels, for the ghost. Kept between drags. */
  ghost: Size;
  /** Where the pointer sat inside the palette button at the start. The drag
   *  overlay is anchored to the button origin while the ghost is sized to the
   *  landing box, so the ghost is re-centred under the pointer by this. */
  grab: Point;
  alt: boolean;
  pointer: Point | null;
  stopTracking: (() => void) | null;
}

export interface PaletteGhost {
  label: string;
  width: number;
  height: number;
  grabX: number;
  grabY: number;
}

function publish(preview: ReturnType<typeof previewAt> | null) {
  const store = useUIBuilderStore.getState();
  if (preview) store.setPaletteDragPreview(preview);
  else if (store.paletteDragPreview) store.setPaletteDragPreview(null);
}

/** The canvas, while the pointer is over it. */
function rectUnder(pointer: Point): DOMRect | null {
  const rect = canvasRect();
  return rect && pointerInside(rect, pointer) ? rect : null;
}

/** The preview for where the pointer is now, or none off the canvas. */
function previewNow(d: Drag, page: UIPage | null, layoutId: string | null) {
  const { pointer, what } = d;
  if (!pointer || !what?.size || !page) return null;
  const rect = rectUnder(pointer);
  if (!rect) return null;
  return previewAt(pointer, rect, what.size, { page, layoutId, bypass: d.alt, label: what.label, whole: what.whole });
}

/** True when the drag brings something in, so the pointer is to be followed. */
function begin(d: Drag, event: DragStartEvent, place: Place): boolean {
  const data = event.active.data.current as DragData;
  useUIBuilderStore.getState().setActiveDragSource(data?.source || null);
  const pointer = event.activatorEvent as PointerEvent;
  d.start = { x: pointer.clientX, y: pointer.clientY };
  d.what = draggedFrom(data, place);
  if (d.what) {
    d.pointer = { ...d.start };
    measureGhost(d, d.what, pointer);
  }
  return !!d.what;
}

/**
 * The ghost is drawn at the size it will land at, a percentage of the canvas,
 * zoom included, and at a small one of its own for what takes no place on the
 * page (a page, a macro). The grab is measured from the palette button's
 * real rect: the library's own measurement is still empty at drag start.
 */
function measureGhost(d: Drag, { size }: Dragged, pointer: PointerEvent) {
  const rect = canvasRect();
  if (!rect) return;
  d.ghost = size ? { w: (size.w / 100) * rect.width, h: (size.h / 100) * rect.height } : { w: 160, h: 40 };
  const item = (pointer.target as Element | null)
    ?.closest('[aria-roledescription="draggable"], [data-drag-face]')
    ?.getBoundingClientRect();
  d.grab = { x: item ? pointer.clientX - item.left : 0, y: item ? pointer.clientY - item.top : 0 };
}

/** Everything a drag leaves behind, cleared; the pointer it last saw. */
function finish(d: Drag): Point | null {
  d.stopTracking?.();
  useUIBuilderStore.getState().setPaletteDragPreview(null);
  useUIBuilderStore.getState().setActiveDragSource(null);
  d.what = null;
  const last = d.pointer;
  d.pointer = null;
  return last;
}

/** The page a drop lands on, and what a drop needs to know of it. */
interface Place {
  page: UIPage | null;
  layoutId: string | null;
  panelElements: PluginExtension[] | undefined;
}

type OnPage = Place & { page: UIPage };

interface Landed {
  what: Dragged;
  at: Placement | null;
}

/**
 * Where a drop on the canvas lands: exactly where the live preview showed it,
 * else (a drop the preview never saw: nothing moved after entering the canvas)
 * the same rule worked out from the last pointer, with Alt from the drag's
 * start or since. Without a size it has no place on the page.
 */
function landing(
  d: Drag,
  event: DragEndEvent,
  last: { preview: ReturnType<typeof previewAt> | null; pointer: Point | null },
  place: OnPage,
): Landed | null {
  const drop = dropOnCanvas(event, d.start, place);
  if (!drop) return null;
  const { what, rect, start } = drop;
  if (last.preview) return { what, at: last.preview.placement };
  if (!what.size) return { what, at: null };
  const bypass = !!(event.activatorEvent as PointerEvent | undefined)?.altKey || d.alt;
  return { what, at: landingAt(last.pointer ?? start, rect, what.size, { ...place, bypass, whole: what.whole }).placement };
}

/** Something brought in that the canvas accepted, from a start that was seen,
 *  with the canvas there to measure against; else null. */
function dropOnCanvas(event: DragEndEvent, start: Point | null, place: Place) {
  if (event.over?.id !== "canvas-drop" || !start) return null;
  const rect = canvasRect();
  const what = rect ? draggedFrom(event.active.data.current as DragData, place) : null;
  return what && rect ? { what, rect, start } : null;
}

interface Adders {
  /** Add a control of `type` on the page where it landed. */
  onAdd: (type: string, landing: Landing) => void;
  onAddCollection: (collection: CollectionSummary, spot: CollectionSpot) => void;
}

/** Add what was dropped at `at`, in the container that is there. */
function bringIn({ what, at }: Landed, { page, layoutId }: OnPage, { onAdd, onAddCollection }: Adders) {
  const { brings } = what;
  const into = at && dropLanding(page, at, layoutId);
  if ("collection" in brings) {
    onAddCollection(brings.collection, { page: page.id, x: at?.x, y: at?.y, layout: layoutId ?? undefined, container: into?.parentId ?? "" });
  } else if (into) {
    onAdd(brings.type, into);
  }
}

export function usePaletteDrop(opts: Place & Adders) {
  const { page, layoutId, panelElements, onAdd, onAddCollection } = opts;
  const activeDragSource = useUIBuilderStore((s) => s.activeDragSource);
  const d = useRef<Drag>({
    start: null, what: null,
    ghost: { w: 120, h: 60 }, grab: { x: 0, y: 0 },
    alt: false, pointer: null, stopTracking: null,
  }).current;

  useAltTracker(d);
  const updatePreview = useCallback(() => publish(previewNow(d, page, layoutId)), [d, page, layoutId]);
  // The pointer listener outlives the render that started the drag, so it
  // redraws through the newest preview: the page as it is now, its snap too.
  const latestPreview = useRef(updatePreview);
  useEffect(() => { latestPreview.current = updatePreview; }, [updatePreview]);
  const trackPointer = usePointerTracker(d, latestPreview);

  const onDragStart = useCallback((event: DragStartEvent) => {
    if (begin(d, event, { page, layoutId, panelElements })) trackPointer();
  }, [d, page, layoutId, panelElements, trackPointer]);

  useAltRedraw(activeDragSource === "palette" || activeDragSource === "collection", updatePreview);

  const onDragEnd = useCallback((event: DragEndEvent) => {
    const preview = useUIBuilderStore.getState().paletteDragPreview;
    const pointer = finish(d);
    if (!page) return;
    const place = { page, layoutId, panelElements };
    const landed = landing(d, event, { preview, pointer }, place);
    if (!landed) return;
    bringIn(landed, place, { onAdd, onAddCollection });
    d.start = null;
  }, [d, page, layoutId, panelElements, onAdd, onAddCollection]);

  const onDragCancel = useCallback(() => {
    finish(d);
    d.start = null;
  }, [d]);

  const add = useCallback((type: string) => {
    if (page) onAdd(type, clickLanding(page, layoutId, defaultElementSize(type, panelElements)));
  }, [page, layoutId, panelElements, onAdd]);

  // A drag in flight when the view unmounts would leave the tracker attached
  // and its footprint in the Builder store for the next visit to draw.
  useEffect(() => () => { finish(d); }, [d]);

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 5 } }));
  return {
    add,
    ghost: activeDragSource ? ghostOf(d) : null,
    dndProps: { sensors, ...DROP_RULES, onDragStart, onDragEnd, onDragCancel },
  };
}

const DROP_RULES = {
  // Pointer-based: the drop is accepted exactly when the pointer is over the
  // canvas, which is also when the snapped preview is showing, so what you see
  // mid-drag and what a release does can never disagree.
  collisionDetection: pointerWithin,
  // No auto-scroll: a palette drag is headed for the canvas, and the list
  // crawling along under the drag both looks broken and feeds scroll
  // compensation into the library's coordinates.
  autoScroll: false,
};

function ghostOf(d: Drag): PaletteGhost | null {
  if (!d.what) return null;
  return { label: d.what.ghost, width: d.ghost.w, height: d.ghost.h, grabX: d.grab.x, grabY: d.grab.y };
}

/** Alt as the window last heard it. Registered before `useAltRedraw`, so a
 *  redraw on the same key sees the new state. */
function useAltTracker(d: Drag) {
  useEffect(() => {
    const track = (e: KeyboardEvent) => { d.alt = e.altKey; };
    window.addEventListener("keydown", track);
    window.addEventListener("keyup", track);
    return () => {
      window.removeEventListener("keydown", track);
      window.removeEventListener("keyup", track);
    };
  }, [d]);
}

/** Alt toggled mid-drag changes the answer without the pointer moving. */
function useAltRedraw(dragging: boolean, redraw: () => void) {
  useEffect(() => {
    if (!dragging) return;
    const onModifier = (e: KeyboardEvent) => {
      if (e.key === "Alt") redraw();
    };
    window.addEventListener("keydown", onModifier);
    window.addEventListener("keyup", onModifier);
    return () => {
      window.removeEventListener("keydown", onModifier);
      window.removeEventListener("keyup", onModifier);
    };
  }, [dragging, redraw]);
}

/** Follow the pointer from the window, redrawing the preview on each move;
 *  `d.stopTracking` lets go. Starting again lets go of the last one first. */
function usePointerTracker(d: Drag, redraw: { current: () => void }) {
  return useCallback(() => {
    d.stopTracking?.();
    const onMove = (ev: PointerEvent) => {
      d.pointer = { x: ev.clientX, y: ev.clientY };
      redraw.current();
    };
    window.addEventListener("pointermove", onMove);
    d.stopTracking = () => {
      window.removeEventListener("pointermove", onMove);
      d.stopTracking = null;
    };
  }, [d, redraw]);
}
