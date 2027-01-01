/**
 * What becomes of a project when a theme it draws is taken from under it: the
 * Theme Studio's Delete, which the server refuses while anything in the
 * project still draws the theme. The project goes to the theme it draws with
 * none chosen, and a page with the theme for its own goes back to the
 * project's. The edit that does it is panelEdits.ts `leaveTheme`; these are
 * the words for it and the theme the Studio is left on.
 */
import type { ThemeSummary } from "../../api/systemClient";
import type { ProjectConfig } from "../../api/types";
import { blankThemeId, projectThemeId } from "../../views/ui-builder/builderTheme";

export interface Leaving {
  /** The theme left to edit: the one the project draws afterwards. */
  next: string;
  /** What it will do, for the question, and what it did, for a delete that then failed. */
  will: string;
  did: string;
}

/** The pages with the theme `id` for their own. */
function pagesWith(project: ProjectConfig, id: string): string[] {
  return project.ui.pages.filter((page) => page.theme_id === id).map((page) => `"${page.name || page.id}"`);
}

const WILL = { project: "switches to", page: "goes back to", pages: "go back to" };
const DID = { project: "now uses", page: "now uses", pages: "now use" };

/** What becomes of the project, which goes to the theme called `next` if it goes to any, and of the pages. */
function told(verbs: typeof WILL, next: string | null, pages: string[]): string {
  const said: string[] = [];
  if (next) said.push(`The project ${verbs.project} ${next}.`);
  if (pages.length === 1) said.push(`The page ${pages[0]} ${verbs.page} the project's theme.`);
  if (pages.length > 1) said.push(`The pages ${pages.join(", ")} ${verbs.pages} the project's theme.`);
  return said.join(" ");
}

export function leavingTheme(project: ProjectConfig, id: string, themes: ThemeSummary[]): Leaving {
  const drawn = projectThemeId(project.ui.settings);
  const pages = pagesWith(project, id);
  if (drawn !== id) return { next: drawn, will: told(WILL, null, pages), did: told(DID, null, pages) };
  const next = blankThemeId(project.ui.settings);
  const name = themes.find((t) => t.id === next)?.name ?? next;
  return { next, will: told(WILL, name, pages), did: told(DID, name, pages) };
}
