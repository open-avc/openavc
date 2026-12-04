/**
 * Where Preview shows the page on screen in the UI Builder.
 *
 * A regular page, a dialog and a sidebar are previewed as themselves. A
 * sub-page is previewed where it is used: on the page that holds a Sub-page
 * Container showing it, with that container switched to it, and with each
 * container around it switched too when the container sits on another
 * sub-page. A container that is a master element is previewed on the first
 * page it draws on. The panel switches the containers in Preview alone
 * (panel.js `_showPageAsRuntimeWould`); nothing reaches another panel.
 *
 * A sub-page no container shows is named as itself, and the panel draws the
 * page it stands in for one (modules/pages.js `standIn`).
 *
 * Which containers show a sub-page is subpageShows.ts, the twin of
 * openavc/ui/subpage_shows.py; of several, the first in its order that is on
 * screen somewhere.
 */

import { useMemo } from "react";
import type { MacroConfig, MasterElement, ProjectConfig, UIPage } from "../../api/types";
import { isSubpage } from "../shared/pageType";
import { masterDrawsOn } from "./reviewMasters";
import { subpageShows, type ShowsSource, type SubpageShows } from "./subpageShows";

export interface PreviewPlace {
  /** The page Preview opens. */
  pageId: string;
  /** Each [Sub-page Container, sub-page] switched to show it, outermost first. */
  shows: [string, string][];
}

export function previewPlace(
  ui: ShowsSource | null | undefined,
  macros: readonly MacroConfig[] | null | undefined,
  page: UIPage,
): PreviewPlace {
  const itself: PreviewPlace = { pageId: page.id, shows: [] };
  if (!isSubpage(page)) return itself;
  const shows = subpageShows(ui, macros);
  return placeOf(shows, ui?.pages ?? [], page.id, new Set([page.id])) ?? itself;
}

/** Where sub-page `subpageId` is shown: the first of its containers that is on
 *  screen somewhere, or null. `seen` are the sub-pages already on the way out. */
function placeOf(
  shows: SubpageShows, pages: readonly UIPage[], subpageId: string, seen: ReadonlySet<string>,
): PreviewPlace | null {
  for (const container of shows.shownIn(subpageId)) {
    const around = holderPlace(shows, pages, container, seen);
    if (around) return { pageId: around.pageId, shows: [...around.shows, [container, subpageId]] };
  }
  return null;
}

/** Where a container is on screen: the page that holds it, the place of the
 *  sub-page it sits on, or for a master the first page it draws on. */
function holderPlace(
  shows: SubpageShows, pages: readonly UIPage[], container: string, seen: ReadonlySet<string>,
): PreviewPlace | null {
  const holder = shows.pageOf(container);
  if (!holder) {
    const master = shows.containers.get(container)?.element as MasterElement | undefined;
    const drawnOn = master && pages.find((page) => masterDrawsOn(master, page));
    return drawnOn ? { pageId: drawnOn.id, shows: [] } : null;
  }
  if (!isSubpage(holder)) return { pageId: holder.id, shows: [] };
  if (seen.has(holder.id)) return null;
  return placeOf(shows, pages, holder.id, new Set([...seen, holder.id]));
}

/** What the canvas tells its frame about the page on screen: in Preview the
 *  place it is shown, and in the design canvas the page itself. The same
 *  object while the place stays the same. */
export function usePreviewPlace(page: UIPage, project: ProjectConfig | null, previewMode: boolean): PreviewPlace {
  const place = previewMode ? previewPlace(project?.ui, project?.macros, page) : { pageId: page.id, shows: [] };
  const key = JSON.stringify(place);
  return useMemo(() => JSON.parse(key) as PreviewPlace, [key]);
}
