/**
 * What the design canvas's selection band is: the press that starts one, its
 * box, and what it selects. The canvas follows the pointer and draws it.
 */

import type { PointerEvent as ReactPointerEvent } from "react";
import type { Placement, UIPage } from "../../api/types";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { elementsIntersectingRect } from "./uiBuilderHelpers";

/** What a band selects on: the page, in the arrangement on the canvas. */
export interface BandPage {
  page: UIPage;
  layoutId: string | null;
  lockedElementIds: ReadonlySet<string>;
}

/** Below this much travel it was a click, and a click clears the selection. */
export function isClick(dx: number, dy: number): boolean {
  return Math.max(Math.abs(dx), Math.abs(dy)) < 3;
}

/** Where a band starts. */
export interface BandPress {
  x: number;
  y: number;
  /** The canvas's box on screen, which the band is measured against. */
  rect: DOMRect;
  /** The selection a Shift press adds to. */
  kept: string[];
}

/** The press that starts a band, or null for one that does not: only the main
 *  button on bare canvas. A pointer-down that landed on an element (even a
 *  locked one, which does not start a drag) is not a marquee. */
export function bandPress(e: ReactPointerEvent, canvas: HTMLElement | null): BandPress | null {
  if (e.button !== 0 || e.target !== e.currentTarget) return null;
  const rect = canvas?.getBoundingClientRect();
  if (!rect?.width || !rect.height) return null;
  const kept = e.shiftKey ? useUIBuilderStore.getState().selectedElementIds : [];
  return { x: e.clientX, y: e.clientY, rect, kept };
}

/** The band from the press to `dx` and `dy` pixels away. */
export function bandAcross({ x, y, rect }: BandPress, dx: number, dy: number): Placement {
  const x0 = ((x - rect.left) / rect.width) * 100;
  const y0 = ((y - rect.top) / rect.height) * 100;
  const x1 = ((x + dx - rect.left) / rect.width) * 100;
  const y1 = ((y + dy - rect.top) / rect.height) * 100;
  return { x: Math.min(x0, x1), y: Math.min(y0, y1), w: Math.abs(x1 - x0), h: Math.abs(y1 - y0) };
}

/** Select what the band touches, on top of what a Shift press began with. */
export function selectTouched(band: Placement, kept: string[], { page, layoutId, lockedElementIds }: BandPage): void {
  // A locked element cannot be picked up on the canvas, so a band that sweeps
  // over one leaves it alone rather than quietly selecting it.
  const hits = elementsIntersectingRect(page, band, layoutId).filter((id) => !lockedElementIds.has(id));
  const { selectElement, selectElements } = useUIBuilderStore.getState();
  const selection = [...new Set([...kept, ...hits])];
  if (selection.length) selectElements(selection);
  else selectElement(null);
}
