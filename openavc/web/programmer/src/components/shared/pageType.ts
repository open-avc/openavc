/**
 * How a panel page is shown, from the page rules (`openavc/ui/page_rules.py`,
 * generated into `projectValues.gen.ts` as `PAGE_RULES`): a regular page in
 * place of the one on screen, an overlay or a sidebar over it, in a box of
 * its own, or a sub-page inside a Sub-page Container, which no page move
 * lands on. A type the page rules do not know, or none, reads as a regular
 * page, which is how the panel draws it.
 *
 * Every Builder check of a page's type asks these: the page tabs and their
 * home marks, the page pickers, the canvas, the page's properties and the
 * page delete's stand-in. `tests/fixtures/page_type_cases.json` holds them and
 * the Python rules to the same answers. What the Builder calls each type is
 * here too (`PAGE_TYPE_LABELS`), for the Add menu, the Page Type list and a
 * new page's name.
 *
 * The panel's own moves, `BACK` and `DISMISS`, are the page rules' too: every
 * picker that offers them and every summary that names them reads them here.
 */

import { PAGE_RULES } from "../../api/projectValues.gen";

export type PageType = (typeof PAGE_RULES.page_types)[number];

/** Close the overlay on top, or with none open go back a page; and close the
 *  overlay on top, nothing else. Moves, never page ids. */
export const { back: BACK, dismiss: DISMISS } = PAGE_RULES.navigation_words;

const NAVIGATION_WORDS: readonly unknown[] = Object.values(PAGE_RULES.navigation_words);

/** Whether a navigation `target` is a page to go to: it is set, and is not
 *  one of the panel's own moves, which name no page. */
export function isPageTarget(target: unknown): boolean {
  return Boolean(target) && !NAVIGATION_WORDS.includes(target);
}

const PAGE_TYPES: readonly unknown[] = PAGE_RULES.page_types;
const OPENS_OVER: readonly PageType[] = PAGE_RULES.opens_over;

/** How `page` is shown: its type when the page rules know it, else a regular page. */
export function pageTypeOf(page: { page_type?: unknown }): PageType {
  const written = page.page_type;
  return PAGE_TYPES.includes(written) ? (written as PageType) : PAGE_RULES.unknown_type_reads_as;
}

/** Whether `page` opens over the page on screen: an overlay or a sidebar. */
export function opensOver(page: { page_type?: unknown }): boolean {
  return OPENS_OVER.includes(pageTypeOf(page));
}

const SHOWN_IN_CONTAINER: readonly PageType[] = PAGE_RULES.shown_in_container;

/** Whether `page` is a sub-page: shown only inside a Sub-page Container. */
export function isSubpage(page: { page_type?: unknown }): boolean {
  return SHOWN_IN_CONTAINER.includes(pageTypeOf(page));
}

/** Whether `page` is shown in place of the page on screen. */
export function isRegularPage(page: { page_type?: unknown }): boolean {
  return !opensOver(page) && !isSubpage(page);
}

/** Whether a page move can land on `page`: every page but a sub-page. */
export function isDestination(page: { page_type?: unknown }): boolean {
  return !isSubpage(page);
}

/** The element type that shows a sub-page. */
export const SUBPAGE_CONTAINER = PAGE_RULES.subpage_container;

/** What the Builder calls each page type, in the page rules' order. */
export const PAGE_TYPE_LABELS: Record<PageType, string> = {
  page: "Page",
  overlay: "Overlay",
  sidebar: "Sidebar",
  subpage: "Sub-page",
};
