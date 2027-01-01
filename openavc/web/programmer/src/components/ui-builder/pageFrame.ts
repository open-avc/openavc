/**
 * How large a page is drawn: the box its controls' percentages are shares of,
 * in reference pixels, for the page review.
 *
 * A regular page fills the screen. A dialog or a sidebar draws in a box of its
 * own, a share of the screen. A sub-page is drawn inside a Sub-page Container,
 * so it is as large as the container showing it, and a project may show one
 * sub-page in several (subpageShows.ts): the review measures the smallest by
 * area, where a control is hardest to press, and names it; of two as small,
 * the first by id. A container's box is its share of the page holding it as
 * that page is drawn in turn, in the arrangement the panel picks for the way
 * the screen is turned; a master element's is its share of the screen. Under
 * "Keep the screen's shape" the sub-page keeps that shape inside the box. The
 * sub-page is drawn inside the container's own border and over its padding,
 * so the border is taken off the box and the padding is not. The border is the
 * one the panel draws: the container's own style's, over the one the theme
 * gives every container.
 *
 * A sub-page no container shows, or shown only by containers that draw nothing
 * (hidden in the arrangement, no box, no size, or sitting on that same
 * sub-page, where the panel draws none), is measured against the screen, as
 * the canvas draws it. Two sub-pages that show each other are each measured in
 * the other's container with the other taken at the size of the screen: the
 * walk outward stops where it would come round.
 *
 * The twin of openavc/ui/page_frame.py, number for number and sentence for
 * sentence: tests/test_ui_review_parity.py runs a project through both, and
 * tests/fixtures/page_frame_cases.json holds both to one set of numbers.
 */

import { PAGE_RULES } from "../../api/projectValues.gen";
import { REM_BASE_PX } from "../../api/uiMinimums.gen";
import type { Layout, MacroConfig, MasterElement, Placement, UIPage } from "../../api/types";
import { isSubpage, opensOver, pageTypeOf } from "../shared/pageType";
import { isPlainObject, own } from "./authoredValues";
import { absolutePlacements, resolveHidden } from "./pageGeometry";
import { screenFrame, type PageFrame } from "./reviewFinding";
import { masterBox } from "./reviewMasters";
import { fixed } from "./sentenceNumbers";
import { subpageShows, type Held, type ShowsSource, type SubpageShows } from "./subpageShows";
import type { ThemeDefaultsOn } from "./themeReferences";
import { referenceBox } from "./touchTarget";

/** The fit that keeps the screen's shape inside the container's box. */
const KEEP_SCREEN_SHAPE = "contain";

/** The border styles that draw no line, so a border width takes up no room. */
const NO_LINE = new Set(["none", "hidden"]);

/** The border the panel draws on each side of a container's box, in pixels:
 *  `max(1px, border_width rem)` where the style names a width and draws a line
 *  (web/panel/modules/paint.js `paintBorder`), else none. The style is the
 *  container's own over the theme's `defaults` for every container
 *  (web/panel/modules/theme.js `styleFor`). */
export function borderPx(element: { style?: unknown }, defaults: Record<string, unknown> | undefined): number {
  const own = isPlainObject(element.style) ? element.style : {};
  const { border_style: line, border_width: width }: Record<string, unknown> = { ...defaults, ...own };
  if (typeof line === "string" && NO_LINE.has(line.trim().toLowerCase())) return 0;
  return typeof width === "number" && width > 0 ? Math.max(1, width * REM_BASE_PX) : 0;
}

interface Size {
  width: number;
  height: number;
}

/** How large each page of one project is drawn. */
export interface PageFrames {
  /** `page`'s frame for each way round the screen is turned. */
  of(page: UIPage): (orientation: string) => PageFrame;
}

/** A side of a dialog's or a sidebar's box: the number it sets, else its type's. */
function side(value: unknown, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? value : fallback;
}

/** A dialog's or a sidebar's own box. */
function overlayFrame(page: UIPage, orientation: string): PageFrame {
  const screen = referenceBox(orientation);
  const sidebar = pageTypeOf(page) === "sidebar";
  const box = sidebar
    ? { width: side(page.overlay?.width, PAGE_RULES.overlay_box.sidebar.width), height: PAGE_RULES.sidebar_height }
    : {
        width: side(page.overlay?.width, PAGE_RULES.overlay_box.overlay.width),
        height: side(page.overlay?.height, PAGE_RULES.overlay_box.overlay.height),
      };
  const width = (box.width / 100) * screen.width;
  const height = (box.height / 100) * screen.height;
  return {
    widthPx: width,
    heightPx: height,
    said: ` Measured at ${fixed(width, 0)}x${fixed(height, 0)}px, the box this ${sidebar ? "sidebar" : "dialog"} draws in.`,
  };
}

/** The arrangement the panel draws `page` in on a screen turned `orientation`:
 *  the one of that orientation, else the primary, else the first. Of two
 *  arrangements under one id only the first is drawn. */
function chosenLayout(page: UIPage, orientation: string): Layout | undefined {
  const seen = new Set<string>();
  const layouts = (page.layouts ?? []).filter((layout) => !seen.has(layout.id) && seen.add(layout.id));
  const primary = layouts.find((layout) => layout.primary) ?? layouts[0];
  return layouts.find((layout) => layout.orientation === orientation) ?? primary;
}

/** Where an element of `page` is drawn on a screen turned `orientation`, in
 *  page percentages, or null when it is not: the arrangement the panel picks
 *  has no box for it, or hides it. */
function boxOn(page: UIPage, elementId: string, orientation: string): Placement | null {
  const layout = chosenLayout(page, orientation);
  if (!layout || resolveHidden(page, layout.id).has(elementId)) return null;
  return own(absolutePlacements(page, layout.id), elementId) ?? null;
}

/** `themeDefaults` is what the theme a page is drawn in gives each control type
 *  (`defaultsOn`, views/ui-builder/builderTheme.ts), none when left out. */
export function pageFrames(
  ui: ShowsSource | null | undefined,
  macros: readonly MacroConfig[] | null | undefined = [],
  themeDefaults?: ThemeDefaultsOn,
): PageFrames {
  const shows: SubpageShows = subpageShows(ui, macros);

  const frame = (page: UIPage, orientation: string, inside: readonly string[]): PageFrame => {
    if (isSubpage(page)) return subpageFrame(page, orientation, inside);
    if (opensOver(page)) return overlayFrame(page, orientation);
    return screenFrame(orientation);
  };

  /** A container's own box, in percentages, and the pixels they are shares of:
   *  the screen for a master element, else its page as drawn. */
  const outerBox = (
    held: Held,
    containerId: string,
    orientation: string,
    inside: readonly string[],
  ): [Placement, Size] | null => {
    if (held.page === null) {
      const master = held.element as MasterElement;
      const box = master.hidden ? null : masterBox(master, orientation);
      return box ? [box, referenceBox(orientation)] : null;
    }
    if (inside.includes(held.page.id)) return null;
    const box = boxOn(held.page, containerId, orientation);
    if (!box) return null;
    const outer = frame(held.page, orientation, inside);
    return [box, { width: outer.widthPx, height: outer.heightPx }];
  };

  /** The box one container draws a sub-page in, in pixels, or null when it
   *  draws none. */
  const containerBox = (containerId: string, orientation: string, inside: readonly string[]): Size | null => {
    const held = shows.containers.get(containerId) as Held;
    const outer = outerBox(held, containerId, orientation, inside);
    if (!outer) return null;
    const [box, outerPx] = outer;
    const border = borderPx(held.element, themeDefaults?.(held.page)[PAGE_RULES.subpage_container]);
    const width = (box.w / 100) * outerPx.width - 2 * border;
    const height = (box.h / 100) * outerPx.height - 2 * border;
    if (!(width > 0 && height > 0)) return null;
    if (held.element.subpage_fit !== KEEP_SCREEN_SHAPE) return { width, height };
    const screen = referenceBox(orientation);
    const shape = screen.width / screen.height;
    const fitted = Math.min(width, height * shape);
    return { width: fitted, height: fitted / shape };
  };

  /** The smallest box a container draws this sub-page in. `inside` is the
   *  sub-pages being measured around it, which no container on one of them
   *  draws it in again. */
  const subpageFrame = (page: UIPage, orientation: string, inside: readonly string[]): PageFrame => {
    let smallest: { area: number; containerId: string; box: Size } | null = null;
    for (const containerId of shows.shownIn(page.id)) {
      const box = containerBox(containerId, orientation, [...inside, page.id]);
      if (!box) continue;
      const area = box.width * box.height;
      if (!smallest || area < smallest.area) smallest = { area, containerId, box };
    }
    if (!smallest) return screenFrame(orientation);
    const { width, height } = smallest.box;
    return {
      widthPx: width,
      heightPx: height,
      said:
        ` Measured at ${fixed(width, 0)}x${fixed(height, 0)}px, as Sub-page Container '${smallest.containerId}' ` +
        `draws this sub-page (the smallest box that shows it).`,
    };
  };

  return { of: (page) => (orientation) => frame(page, orientation, []) };
}
