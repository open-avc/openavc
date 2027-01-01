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
 *
 * What a collection brought that is left to do on a control is said there too,
 * and chosen in its properties (components/collections/LeftOnControl.tsx).
 */

import { useMemo } from "react";
import type { MasterElement, ProjectConfig, UIPage } from "../../api/types";
import { pageFrames } from "./pageFrame";
import { leftInWords } from "../../store/collectionLeft";
import { useCollectionsStore } from "../../store/collectionsStore";
import { reviewWarningsByElement } from "./pageReview";
import type { ThemeDefaultsOn } from "./themeReferences";

/** What the canvas hands the review beside the page and its arrangement. */
export interface CanvasReview {
  /** Preview uses the page instead of laying it out, so it shows no badges. */
  previewMode: boolean;
  /** The masters draw under the page and are not on it, so the review cannot
   *  see them unless they are handed over. Dragging a control onto the nav bar
   *  is a canvas gesture, which is where it has to be said. */
  masters?: MasterElement[];
  /** The open project: the pages and macros that say which box a dialog, a
   *  sidebar or a sub-page is drawn in. */
  project: ProjectConfig | null | undefined;
  /** What the theme a page is drawn in gives each control type: a slider's
   *  thumb and a Sub-page Container's border are measured as it draws them. */
  themeDefaults: ThemeDefaultsOn | undefined;
}

/** The warnings for `page` in the arrangement `layoutId`, by element id. */
export function useCanvasWarnings(
  page: UIPage,
  layoutId: string | null,
  { previewMode, masters, project, themeDefaults }: CanvasReview,
): Map<string, string> {
  const ui = project?.ui;
  const macros = project?.macros;
  const reviewed = useMemo(
    () =>
      previewMode
        ? new Map<string, string>()
        : reviewWarningsByElement(page, layoutId, {
            theme: themeDefaults?.(page).slider,
            masters,
            frame: pageFrames(ui, macros, themeDefaults).of(page),
          }),
    [page, previewMode, layoutId, themeDefaults, masters, ui, macros],
  );
  const added = useCollectionsStore((s) => s.added);
  return useMemo(() => (previewMode ? reviewed : together(leftInWords(added), reviewed)), [previewMode, reviewed, added]);
}

/** Both of what is said of a control, the first first. */
function together(first: Map<string, string>, then: Map<string, string>): Map<string, string> {
  const said = (id: string) => [first.get(id), then.get(id)].filter(Boolean).join("\n\n");
  return new Map([...first.keys(), ...then.keys()].map((id) => [id, said(id)]));
}
