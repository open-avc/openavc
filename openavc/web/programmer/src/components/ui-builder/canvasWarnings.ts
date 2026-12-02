/**
 * The design canvas's warning badges: everything the arrangement on the canvas
 * will draw wrong, one string per element.
 *
 * It is the review the AI write path answers with (pageReview.ts): a control
 * starved of the parts inside it that do not shrink, two controls on top of
 * each other, one drawn over a master element the panel draws underneath it,
 * one hanging out of its container, one with no box at all, one too small for
 * a finger, and a binding this element type's renderer never reads. It runs
 * live, not just on Validate: a status light gets starved by dragging as
 * easily as by sizing, and the badge is the moment to notice. Each message
 * carries the pixels and the percentage of the real container to type instead.
 */

import { useMemo } from "react";
import type { MasterElement, ProjectConfig, UIPage } from "../../api/types";
import { pageFrames } from "./pageFrame";
import { reviewWarningsByElement, sliderThemeDefaults } from "./pageReview";

/** What the canvas hands the review beside the page and its arrangement. */
export interface CanvasReview {
  /** Preview uses the page instead of laying it out, so it shows no badges. */
  previewMode: boolean;
  /** The masters draw under the page and are not on it, so the review cannot
   *  see them unless they are handed over. Dragging a control onto the nav bar
   *  is a canvas gesture, which is where it has to be said. */
  masters?: MasterElement[];
  /** The open project: its slider theme, and the pages and macros that say
   *  which box a dialog, a sidebar or a sub-page is drawn in. */
  project: ProjectConfig | null | undefined;
}

/** The warnings for `page` in the arrangement `layoutId`, by element id. */
export function useCanvasWarnings(
  page: UIPage,
  layoutId: string | null,
  { previewMode, masters, project }: CanvasReview,
): Map<string, string> {
  // The theme slice is the store's own object, or null, so it is stable across
  // renders and can be a dependency without reviewing again on every one.
  const theme = sliderThemeDefaults(project);
  const ui = project?.ui;
  const macros = project?.macros;
  return useMemo(
    () =>
      previewMode
        ? new Map<string, string>()
        : reviewWarningsByElement(page, layoutId, { theme, masters, frame: pageFrames(ui, macros).of(page) }),
    [page, previewMode, layoutId, theme, masters, ui, macros],
  );
}
