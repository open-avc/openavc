/**
 * How far across its page a Web Page element's view can start.
 *
 * A panel never starts the view past where the page's right edge meets the
 * box's (openavc/web/panel/modules/web.js `furthestLeft`), so a From Left
 * over that shows the same part of the page as the limit does. This is the
 * Builder's copy of that sum, for saying the limit under the field; both run
 * tests/fixtures/web_view_cases.json.
 */

/** The most From Left moves the view of a page drawn `pageWidth` pixels wide
 *  at `zoomPercent`, in the page's own pixels. */
export function furthestLeft(pageWidth: number, zoomPercent: number): number {
  return pageWidth - (pageWidth * 100) / zoomPercent;
}
