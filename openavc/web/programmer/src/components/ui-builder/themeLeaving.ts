/**
 * What becomes of a project when a theme it draws is taken from under it: the
 * Theme Studio's Delete, which the server refuses while anything in the
 * project still draws the theme. The project goes to the theme it draws with
 * none chosen, and a page with the theme for its own goes back to the
 * project's. The edit that does it is panelEdits.ts `leaveTheme`; these are
 * the words for it and the theme the Studio is left on.
 */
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

export function leavingTheme(project: ProjectConfig, id: string, nameOf: (id: string) => string): Leaving {
  const settings = project.ui.settings;
  const drawn = projectThemeId(settings) === id;
  const next = drawn ? blankThemeId(settings) : projectThemeId(settings);
  const pages = pagesWith(project, id);
  const named = pages.join(", ");
  const many = pages.length > 1;
  const will = [
    drawn && `The project switches to ${nameOf(next)}.`,
    pages.length > 0 && (many ? `The pages ${named} go back to the project's theme.` : `The page ${named} goes back to the project's theme.`),
  ];
  const did = [
    drawn && `The project now uses ${nameOf(next)}.`,
    pages.length > 0 && (many ? `The pages ${named} now use the project's theme.` : `The page ${named} now uses the project's theme.`),
  ];
  return { next, will: will.filter(Boolean).join(" "), did: did.filter(Boolean).join(" ") };
}
