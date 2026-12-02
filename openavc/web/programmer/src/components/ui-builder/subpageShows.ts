/**
 * Which Sub-page Containers show which sub-pages in a project, and where each
 * container sits.
 *
 * A container shows the sub-page it opens on (its default) and any one a Show
 * Sub-page switches it to: a control's action, wherever an action nests
 * (`elementActions`), or a macro's step, branches included (`placedSteps`).
 * Two readers ask: the page review, for how large a sub-page is drawn
 * (pageFrame.ts), and Validate, for a container told to show a sub-page it is
 * drawn inside (`chainAround`), which the panel never draws.
 *
 * Of two containers under one id the first is taken, pages in order and then
 * the master elements. The twin of openavc/ui/subpage_shows.py, answer for
 * answer.
 */

import type { MacroConfig, MasterElement, UIElement, UIPage } from "../../api/types";
import { SUBPAGE_CONTAINER, isSubpage } from "../shared/pageType";
import { placedSteps } from "./bindingActions";
import { elementActions } from "./reviewActions";

/** The action and the macro step that switch a container. */
const SWITCH = "ui.subpage";

/** One Sub-page Container and what holds it: `page` is the page it sits on,
 *  or null for one that is a master element. */
export interface Held {
  element: UIElement;
  page: UIPage | null;
}

/** What a project's pages, master elements and macros say about its containers. */
export interface SubpageShows {
  /** Each Sub-page Container by id, with what holds it. */
  containers: ReadonlyMap<string, Held>;
  /** The ids of the containers that show sub-page `pageId`, in text order. */
  shownIn(pageId: unknown): string[];
  /** The page a container sits on: null for one that is a master element, and
   *  for an id that is no container. */
  pageOf(containerId: unknown): UIPage | null;
  /**
   * How sub-page `pageId` comes to be drawn around container `containerId`, or
   * null when it never is. Empty when the container sits on that sub-page;
   * otherwise each link from the sub-page inward, `[container, the sub-page it
   * shows]`: the first container sits on `pageId`, each next one on the
   * sub-page before it, and the last shows the sub-page `containerId` sits on.
   * The shortest chain, and of two as short the one met first walking outward
   * through each sub-page's containers in text order.
   */
  chainAround(containerId: unknown, pageId: unknown): [string, string][] | null;
}

/** What a project needs to hold for its containers to be read. */
export interface ShowsSource {
  pages?: readonly UIPage[];
  master_elements?: readonly MasterElement[];
}

function text(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

/** The [container, page] of each Show Sub-page among these actions or steps. */
function namedBy(actions: readonly object[]): [unknown, unknown][] {
  return (actions as readonly { action?: unknown; container?: unknown; page?: unknown }[])
    .filter((action) => action.action === SWITCH)
    .map((action) => [action.container, action.page]);
}

function heldContainers(pages: readonly UIPage[], masters: readonly MasterElement[]): Map<string, Held> {
  const found = new Map<string, Held>();
  const hold = (element: UIElement, page: UIPage | null) => {
    const id = text(element?.id);
    if (id === null || element.type !== SUBPAGE_CONTAINER) return;
    if (!found.has(id)) found.set(id, { element, page });
  };
  for (const page of pages) for (const element of page.elements ?? []) hold(element, page);
  for (const master of masters) hold(master, null);
  return found;
}

/** Every [container, page] the project writes: each container's default, each
 *  control's Show Sub-page action, each macro's step. */
function switches(
  containers: ReadonlyMap<string, Held>,
  pages: readonly UIPage[],
  masters: readonly MasterElement[],
  macros: readonly MacroConfig[],
): [unknown, unknown][] {
  const named: [unknown, unknown][] = [...containers].map(([id, held]) => [id, held.element.default_page]);
  const elements: UIElement[] = [...pages.flatMap((page) => page.elements ?? []), ...masters];
  for (const element of elements) {
    named.push(...namedBy(elementActions(element).map(([, action]) => action)));
  }
  for (const macro of macros) {
    named.push(...namedBy(placedSteps(macro.steps).map(([, step]) => step)));
  }
  return named;
}

function bothText(pair: [unknown, unknown]): pair is [string, string] {
  return typeof pair[0] === "string" && typeof pair[1] === "string";
}

/** One project's containers, read once and asked many times. */
class Shows {
  readonly containers: ReadonlyMap<string, Held>;
  private readonly pages: readonly UIPage[];
  private readonly masters: readonly MasterElement[];
  private readonly macros: readonly MacroConfig[];
  private readonly subpages: ReadonlySet<string>;
  private shows: Map<string, string[]> | null = null;

  constructor(pages: readonly UIPage[], masters: readonly MasterElement[], macros: readonly MacroConfig[]) {
    this.pages = pages;
    this.masters = masters;
    this.macros = macros;
    this.containers = heldContainers(pages, masters);
    this.subpages = new Set(pages.filter(isSubpage).flatMap((page) => text(page.id) ?? []));
  }

  /** Each sub-page's id with the ids of the containers that show it, each
   *  once and in text order. Read when first asked. */
  private shownBy(): Map<string, string[]> {
    if (this.shows) return this.shows;
    const found = new Map<string, Set<string>>();
    const written = switches(this.containers, this.pages, this.masters, this.macros).filter(bothText);
    for (const [container, page] of written) {
      if (!this.containers.has(container) || !this.subpages.has(page)) continue;
      found.set(page, (found.get(page) ?? new Set<string>()).add(container));
    }
    this.shows = new Map([...found].map(([page, named]) => [page, [...named].sort()]));
    return this.shows;
  }

  shownIn(pageId: unknown): string[] {
    return typeof pageId === "string" ? this.shownBy().get(pageId) ?? [] : [];
  }

  pageOf(containerId: unknown): UIPage | null {
    const held = typeof containerId === "string" ? this.containers.get(containerId) : undefined;
    return held?.page ?? null;
  }

  /** The id of the sub-page a container sits on: null on any other page, for
   *  a master element, and for an id that is no container. */
  private subpageAround(containerId: unknown): string | null {
    const home = text(this.pageOf(containerId)?.id);
    return home !== null && this.subpages.has(home) ? home : null;
  }

  /** Each [container, sub-page] that shows one of these sub-pages, in their order. */
  private shownFrom(subpages: readonly string[]): [string, string][] {
    return subpages.flatMap((shown) => this.shownIn(shown).map((container): [string, string] => [container, shown]));
  }

  /** Each sub-page drawn around sub-page `home`, with the link that leads
   *  inward from it: ring by ring outward, and no further than the ring that
   *  reaches `until`. */
  private walkOutward(home: string, until: string): Map<string, [string, string]> {
    const inward = new Map<string, [string, string]>();
    const reached = new Set([home]);
    let frontier = [home];
    while (frontier.length && !reached.has(until)) {
      const outer: string[] = [];
      for (const [container, shown] of this.shownFrom(frontier)) {
        const around = this.subpageAround(container);
        if (around === null || reached.has(around)) continue;
        reached.add(around);
        inward.set(around, [container, shown]);
        outer.push(around);
      }
      frontier = outer;
    }
    return inward;
  }

  chainAround(containerId: unknown, pageId: unknown): [string, string][] | null {
    const home = this.subpageAround(containerId);
    if (home === null || typeof pageId !== "string") return null;
    const inward = this.walkOutward(home, pageId);
    if (pageId !== home && !inward.has(pageId)) return null;
    const chain: [string, string][] = [];
    let cursor = pageId;
    while (cursor !== home) {
      const link = inward.get(cursor) as [string, string];
      chain.push(link);
      cursor = link[1];
    }
    return chain;
  }
}

export function subpageShows(
  ui: ShowsSource | null | undefined,
  macros: readonly MacroConfig[] | null | undefined = [],
): SubpageShows {
  const shows = new Shows(ui?.pages ?? [], ui?.master_elements ?? [], macros ?? []);
  return {
    containers: shows.containers,
    shownIn: (pageId) => shows.shownIn(pageId),
    pageOf: (containerId) => shows.pageOf(containerId),
    chainAround: (containerId, pageId) => shows.chainAround(containerId, pageId),
  };
}
