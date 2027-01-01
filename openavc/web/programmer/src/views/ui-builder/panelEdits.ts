/**
 * The UI Builder's edits of the panel as a whole, where elementEdits.ts has
 * those of one control or master: choosing a theme for the project or for one
 * page, leaving one that is about to be deleted, clearing the overrides tuned on it, putting every control's styles back to it, the project
 * stylesheet and Panel Settings. Each is one undo entry (useEditRun.ts).
 *
 * Choosing a theme clears every setting that paints over a theme (the
 * accent, the font and the overrides: the theme rule's table, through
 * `settingsOverThemeBlank`), which were tuned for the theme before it (a blue
 * accent carried onto a gold theme looks wrong), and sets the light or dark
 * treatment the panel falls back on when the theme cannot be found. The
 * Properties panel's theme list and the Theme Studio both choose through it.
 * A page's own theme changes nothing else: the settings over a theme are the
 * project's, and are not painted over it.
 * Clearing the overrides clears the same settings and joins the run in
 * progress (the Theme Studio clears them as it saves, switches to or deletes a
 * theme), where every other edit here is an entry of its own.
 */
import { useCallback } from "react";
import type { ProjectConfig, UIPage, UISettings } from "../../api/types";
import { PROJECT_VALUES } from "../../api/projectValues.gen";
import type { ThemeMode } from "../../api/systemClient";
import { showSuccess } from "../../store/toastStore";
import {
  blankThemeId, projectThemeId, settingsOverThemeBlank, type ChosenTheme, type ThemeDefaults, type ThemeSummary,
} from "./builderTheme";
import { projectEdit, type EditRun, type ProjectEdit } from "./useEditRun";

/**
 * The light or dark treatment a project falls back on when its theme cannot
 * be found: the one the server's theme rule gave the theme, as the server's
 * answer to the save that made it or in the list (its `mode`), and
 * the project schema's default for a theme the list lacks.
 */
function themeFallbackMode(themes: ThemeSummary[], { id, mode }: ChosenTheme): string {
  return mode ?? themes.find((t) => t.id === id)?.mode ?? PROJECT_VALUES.UISettings.theme.default;
}

/** A page with each control's style overrides removed wherever its type's
 *  theme defaults name the property. A type the theme says nothing about is
 *  left exactly as it was. */
function withoutThemeStyles(page: UIPage, defaults: ThemeDefaults): UIPage {
  return {
    ...page,
    elements: page.elements.map((el) => {
      const keysToReset = new Set(Object.keys(defaults[el.type] || {}));
      if (keysToReset.size === 0) return el;
      const cleaned: Record<string, unknown> = {};
      for (const [k, v] of Object.entries(el.style || {})) {
        if (!keysToReset.has(k)) cleaned[k] = v;
      }
      return { ...el, style: cleaned };
    }),
  };
}

/** A project's settings with a theme chosen. */
function settingsWith(settings: UISettings, themes: ThemeSummary[], chosen: ChosenTheme): UISettings {
  const theme = themeFallbackMode(themes, chosen);
  return { ...settings, theme_id: chosen.id, theme, ...settingsOverThemeBlank() };
}

function chooseTheme(project: ProjectConfig, themes: ThemeSummary[], chosen: ChosenTheme): ProjectEdit {
  return projectEdit(project, { settings: settingsWith(project.ui.settings, themes, chosen) }, "Change theme");
}

/** The pages with each one `of` says so given `own`, the theme that is its own. */
function pagesIn(pages: UIPage[], own: Pick<UIPage, "theme_id">, of: (page: UIPage) => boolean): UIPage[] {
  return pages.map((page) => (of(page) ? { ...page, ...own } : page));
}

function choosePageTheme(project: ProjectConfig, pageId: string, id: string): ProjectEdit {
  return projectEdit(project, { pages: pagesIn(project.ui.pages, { theme_id: id }, (page) => page.id === pageId) }, "Change page theme");
}

/** Nothing in the project draws the theme `id` any more (themeLeaving.ts says it in words). */
function leaveTheme(project: ProjectConfig, themes: ThemeSummary[], id: string): ProjectEdit {
  const { settings, pages } = project.ui;
  return projectEdit(project, {
    settings: projectThemeId(settings) === id ? settingsWith(settings, themes, { id: blankThemeId(settings) }) : settings,
    pages: pagesIn(pages, { theme_id: "" }, (page) => page.theme_id === id),
  }, "Change theme");
}

function clearThemeOverrides(project: ProjectConfig): ProjectEdit {
  return projectEdit(project, { settings: { ...project.ui.settings, ...settingsOverThemeBlank() } }, "Edit theme overrides");
}

/** On every page drawn in the theme `id`. */
function resetStylesToTheme(project: ProjectConfig, { id, defaults }: ThemeRead): ProjectEdit {
  const inIt = (page: UIPage) => (page.theme_id || projectThemeId(project.ui.settings)) === id;
  const pages = project.ui.pages.map((page) => (inIt(page) ? withoutThemeStyles(page, defaults) : page));
  return projectEdit(project, { pages }, "Reset element styles to theme");
}

function saveStylesheet(project: ProjectConfig, css: string): ProjectEdit {
  return projectEdit(project, { custom_css: css }, "Edit project stylesheet");
}

function saveSettings(project: ProjectConfig, settings: UISettings, css?: string): ProjectEdit {
  const changes = css === undefined ? { settings } : { settings, custom_css: css };
  return projectEdit(project, changes, "Edit project settings");
}

export interface PanelEdits {
  /** Choose a theme; `mode` is the server's answer for one a save just made, which the list may not hold yet. */
  chooseTheme: (id: string, mode?: ThemeMode) => void;
  /** Give a page a theme of its own; blank is the project's again. */
  choosePageTheme: (pageId: string, id: string) => void;
  /** Have nothing draw this theme, before it is deleted. */
  leaveTheme: (id: string) => void;
  clearOverrides: () => void;
  resetStyles: () => void;
  saveStylesheet: (css: string) => void;
  /** Panel Settings, with the project stylesheet when it put an example there. */
  saveSettings: (settings: UISettings, css?: string) => void;
}

/** The theme these edits read: the theme list (for the fallback treatment),
 *  and the theme on screen with its control defaults (for the reset). */
interface ThemeRead {
  themes: ThemeSummary[];
  id: string;
  defaults: ThemeDefaults;
}

/** The edits bound to the project as last drawn. Choosing a theme keeps its
 *  identity until the project, the theme list or the run changes, as the
 *  page's handler did; nothing reads the others' identity. */
export function usePanelEdits(project: ProjectConfig | null, run: EditRun, theme: ThemeRead): PanelEdits {
  const { themes } = theme;
  const choose = useCallback((id: string, mode?: ThemeMode) => {
    if (project) run.commit(chooseTheme(project, themes, { id, mode }));
  }, [project, themes, run]);
  const clearOverrides = useCallback(() => {
    if (project) run.join(clearThemeOverrides(project));
  }, [project, run]);
  return {
    chooseTheme: choose,
    choosePageTheme: (pageId, id) => {
      if (project) run.commit(choosePageTheme(project, pageId, id));
    },
    leaveTheme: (id) => {
      if (project) run.commit(leaveTheme(project, themes, id));
    },
    clearOverrides,
    resetStyles: () => {
      if (!project) return;
      run.commit(resetStylesToTheme(project, theme));
      showSuccess("Element styles reset to theme defaults");
    },
    saveStylesheet: (css) => {
      if (!project) return;
      run.commit(saveStylesheet(project, css));
      showSuccess("Project stylesheet saved");
    },
    saveSettings: (settings, css) => {
      if (project) run.commit(saveSettings(project, settings, css));
    },
  };
}
