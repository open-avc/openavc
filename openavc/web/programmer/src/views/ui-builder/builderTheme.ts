/**
 * The theme as the UI Builder shows it: the list of themes and the effective
 * default of every themed property for each control type. The canvas is the
 * panel itself, which reads the theme on its own.
 *
 * `projectThemeId` is the theme a project draws: its theme id, else the one the
 * project schema gives its light or dark setting (`blank_from` in
 * projectValues.gen.ts), as the panel reads it (modules/project_values.js). The
 * page reads the theme under it, and the theme list, the Theme Studio and the
 * Studio's Delete all take it from here.
 *
 * The settings that paint over a theme (the accent, the font and the theme
 * overrides) are the theme rule's table (`settings_over_theme` in
 * themeValues.gen.ts), and everything here that blanks or paints them reads
 * it: `settingsOverThemeBlank` is what choosing a theme writes (the Builder's
 * choice, the Theme Studio's preview and its clear), `variablesSetOver` the
 * variables a project's settings paint, and `variablesOver` THE Builder's copy
 * of the variables the panel draws a project with (modules/theme.js
 * `variablesOver` over its `fallbackTheme`).
 *
 * `effectiveThemeDefaults` is the Builder's copy of where the panel's
 * stylesheet gets each control's look: the theme's own `element_defaults`
 * (one that names a variable drawn as that variable, themeReferences.ts),
 * then, from the variables the panel draws with, the button colours for the
 * button-like types, the accent and surface for the interactive ones, the
 * panel text colour for the rest, and the corner radius and font for all. A
 * property missing here shows blank in the Properties panel instead of the
 * value the control is drawn with, so a new themed property is added here as
 * well as in the panel's CSS. Text size is not here: the canvas reports what
 * it drew (uiBuilderStore.textDefaultsRem).
 *
 * `blankLook` is what the panel draws for a project that leaves its accent or
 * its font blank, which Panel Settings shows in those two fields.
 *
 * `projectElementDefaults` is each type's defaults as the theme holds them,
 * read once for a project, for Validate (projectIssues.ts), which also runs
 * where the Builder is not open. The server's twin is `project_element_defaults`
 * in openavc/core/themes.py.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { blankDrawn } from "../../api/projectValues";
import { PROJECT_VALUES } from "../../api/projectValues.gen";
import { THEME_VALUES } from "../../api/themeValues.gen";
import { getTunnelPrefix, listThemes } from "../../api/restClient";
import { themeAddress, type ThemeSummary } from "../../api/systemClient";
import type { UISettings } from "../../api/types";
import { showError } from "../../store/toastStore";
import { useThemeFilesStore } from "../../store/themeFilesStore";
import { drawnElementDefaults, followedVariables, type ThemeDefaults } from "../../components/ui-builder/themeReferences";

export type { ThemeDefaults, ThemeSummary };

interface ThemeFile {
  variables?: Record<string, unknown>;
  element_defaults?: Record<string, unknown>;
}

/** Types whose base colours come from the button_* variables. */
const BUTTON_TYPES = ["button", "page_nav", "camera_preset", "keypad"];
/** Types given the accent (--el-accent) and surface (--el-surface) at render. */
const INTERACTIVE_TYPES = ["slider", "fader", "color_picker", "select", "text_input", "page_nav", "keypad"];
/** Types that inherit the panel's text colour through CSS. */
const PANEL_TEXT_TYPES = [
  "label", "slider", "fader", "color_picker", "gauge", "level_meter", "list", "select", "text_input",
  "group", "clock", "matrix", "status_led",
];
/** Where each button colour comes from, and the property it fills. */
const BUTTON_COLOURS: Array<[string, string]> = [
  ["button_bg", "bg_color"],
  ["button_text", "text_color"],
  ["button_border", "border_color"],
];

/** A project's settings as the theme reads them, any of them absent. */
export type ThemeSettings = Partial<UISettings> | Readonly<Record<string, unknown>> | undefined;

const OVER_THEME = THEME_VALUES.settings_over_theme;

/** The project settings value `setting` holds. */
function settingOf(settings: ThemeSettings, setting: string): unknown {
  return (settings as Record<string, unknown> | undefined)?.[setting];
}

/** A map of named values (a theme's variables, an override map), or null for anything else. */
function namedValues(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

/** A value that leaves the theme's own in place: none, or empty text. */
function leavesTheTheme(value: unknown): boolean {
  return value == null || value === "";
}

/** Each setting over a theme at its blank, keyed by setting: what choosing a
 *  theme writes, since each was tuned for the theme before it. A map is a
 *  fresh one each call. */
export function settingsOverThemeBlank(): Partial<UISettings> {
  return Object.fromEntries(
    OVER_THEME.map(({ setting, blank }) => [setting, typeof blank === "object" ? { ...blank } : blank]),
  ) as Partial<UISettings>;
}

/** The theme variables a project's settings paint over its theme, in the
 *  table's order (`theme_overrides` naming its own, the others one each, a
 *  later one winning); a blank setting or override paints nothing. */
export function variablesSetOver(settings: ThemeSettings): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const { setting, variable } of OVER_THEME) {
    const value = settingOf(settings, setting);
    const given = variable === null ? namedValues(value) : { [variable]: value };
    for (const [name, v] of Object.entries(given ?? {})) {
      if (!leavesTheTheme(v)) out[name] = v;
    }
  }
  return out;
}

/**
 * THE Builder's copy of the variables the panel draws a project with: the
 * theme's own, or for a theme that cannot be had (`null`) none, the light
 * built-in's for a project set to light; with the project's settings over
 * them. A variable left out or blank draws the stylesheet's own (its fallback
 * in the theme rule's table).
 */
export function variablesOver(variables: Record<string, unknown> | null, settings: ThemeSettings): Record<string, unknown> {
  const own = variables ?? (settingOf(settings, "theme") === "light" ? THEME_VALUES.light_fallback : {});
  return { ...namedValues(own), ...variablesSetOver(settings) };
}

/** The variables the panel draws a theme with (`null` or undefined: one that
 *  cannot be had, or is not read yet), with the project's settings over them. */
function themeVariablesOver(theme: ThemeFile | null | undefined, settings: ThemeSettings): Record<string, unknown> {
  return variablesOver(theme ? namedValues(theme.variables) ?? {} : null, settings);
}

/** Each type's defaults as the theme holds them, each one that names a
 *  variable drawn as that variable: what the panel merges under a control's
 *  style (theme.js `styleFor`). */
function ownDefaultsOf(theme: ThemeFile | null | undefined, settings: ThemeSettings): ThemeDefaults {
  return drawnElementDefaults(theme?.element_defaults, themeVariablesOver(theme, settings));
}

/** The theme with this id, read from the server; null for one that cannot be read. */
function readTheme(themeId: string): Promise<ThemeFile | null> {
  return fetch(`${getTunnelPrefix()}/api${themeAddress(themeId)}`)
    .then((res) => (res.ok ? res.json() : null))
    .catch(() => null);
}

/** Each type's defaults as the theme a project draws holds them, read now. */
export async function projectElementDefaults(settings: Partial<UISettings> | undefined): Promise<ThemeDefaults> {
  return ownDefaultsOf(await readTheme(projectThemeId(settings)), settings);
}

/** Every type's effective defaults for a theme (`null`: one that cannot be
 *  had, which the panel draws as its fallback), with the project's settings
 *  over its variables. */
export function effectiveThemeDefaults(theme: ThemeFile | null, settings?: ThemeSettings): ThemeDefaults {
  const vars = themeVariablesOver(theme, settings);
  const out: ThemeDefaults = drawnElementDefaults(theme?.element_defaults, vars);
  fillButtonColours(out, vars);
  fillInteractive(out, vars);
  fillPanelText(out, vars);
  fillBaseline(out, vars);
  return out;
}

function entry(out: ThemeDefaults, type: string): Record<string, unknown> {
  return (out[type] ??= {});
}

/** The button colours, where the theme's own defaults leave them unset. */
function fillButtonColours(out: ThemeDefaults, vars: Record<string, unknown>) {
  for (const t of BUTTON_TYPES) {
    const d = entry(out, t);
    for (const [variable, prop] of BUTTON_COLOURS) {
      if (vars[variable] && !d[prop]) d[prop] = vars[variable];
    }
  }
}

/** The accent and surface, set at render, so they win over the defaults. */
function fillInteractive(out: ThemeDefaults, vars: Record<string, unknown>) {
  for (const t of INTERACTIVE_TYPES) {
    const d = entry(out, t);
    if (vars.accent) d.accent_color = vars.accent;
    if (vars.surface) d.track_color = vars.surface;
  }
}

/** The panel's text colour, where the type has none of its own. */
function fillPanelText(out: ThemeDefaults, vars: Record<string, unknown>) {
  if (!vars.panel_text) return;
  for (const t of PANEL_TEXT_TYPES) {
    const d = entry(out, t);
    if (!d.text_color) d.text_color = vars.panel_text;
  }
}

/** The corner radius and font every type inherits when nothing else sets them. */
function fillBaseline(out: ThemeDefaults, vars: Record<string, unknown>) {
  const baseline: Record<string, unknown> = {};
  if (vars.border_radius) baseline.border_radius = vars.border_radius;
  if (vars.font_family) baseline.font_family = vars.font_family;
  for (const d of Object.values(out)) {
    for (const [k, v] of Object.entries(baseline)) {
      if (d[k] === undefined) d[k] = v;
    }
  }
}

/** What the panel draws for a blank Accent Color and a blank Font Family. */
export interface BlankLook {
  accent: string;
  font: string;
}

/** Each variable's fallback: what the panel's stylesheet draws without it. */
const STYLESHEET: Record<string, string> = Object.fromEntries(THEME_VALUES.variables.map((v) => [v.name, v.fallback]));

/** What the panel draws for the one variable `setting` paints, were that
 *  setting blank: the theme's (`variables`, null for one that cannot be had)
 *  with every other setting over it, else the stylesheet's. */
function drawnWhenBlank(variables: Record<string, unknown> | null, settings: ThemeSettings, setting: string): string {
  const entry = OVER_THEME.find((s) => s.setting === setting);
  const variable = entry?.variable;
  if (!entry || !variable) throw new Error(`No setting over a theme named "${setting}" paints one variable`);
  const drawn = variablesOver(variables, { ...settings, [setting]: entry.blank });
  return String(drawn[variable] ?? "") || STYLESHEET[variable];
}

/**
 * What the panel draws for a blank accent and font (web/panel/modules/theme.js),
 * from the theme's own variables (`null` for a theme that could not be read,
 * which the panel draws as its fallback) and the project's settings: the
 * theme with every other setting over it, else the panel stylesheet's.
 */
export function blankLook(variables: Record<string, unknown> | null, settings: ThemeSettings): BlankLook {
  return {
    accent: drawnWhenBlank(variables, settings, "accent_color"),
    font: drawnWhenBlank(variables, settings, "font_family"),
  };
}

/** A project's light or dark setting and its theme id, as written: either may be absent. */
export type ThemeChoice = Partial<Pick<UISettings, "theme" | "theme_id">> | undefined;

const SETTINGS = PROJECT_VALUES.UISettings;

/** THE theme a project draws: its theme id, else `blankThemeId`'s. */
export function projectThemeId(settings: ThemeChoice): string {
  return settings?.theme_id || blankThemeId(settings);
}

/**
 * The theme a project with no theme id draws: the one the schema names for its
 * light or dark setting, a word it does not name reading as the default
 * setting's.
 */
export function blankThemeId(settings: ThemeChoice): string {
  return blankDrawn(SETTINGS.theme_id, settings?.theme);
}

/**
 * The theme list, and the theme a project draws (`projectThemeId`) read from
 * the server: again when it changes, on `refetch` (the Theme Studio saved the
 * same theme id with changed contents), and, both of them, when a saved theme
 * changed on the server (`themes.changed`: another tab, the assistant, a
 * project replaced). From it, each control type's defaults, with the
 * project's settings painted over the theme as the panel paints them, each
 * type's defaults as the theme holds them (`ownDefaults`, which the panel merges
 * under a control's style: theme.js `styleFor`), which of those follow a theme
 * variable (`follows`, so a field can say so), and the theme's own variables,
 * as saved. A theme that cannot be read shows the
 * defaults of the panel's fallback for it, and its variables are null, as
 * they are until the first read answers (no defaults until then). `id` is the
 * theme read.
 */
export function useBuilderTheme(settings: Partial<UISettings> | undefined) {
  const themeId = projectThemeId(settings);
  const [themes, setThemes] = useState<ThemeSummary[]>([]);
  // undefined until the first read answers; null for a theme that cannot be read.
  const [theme, setTheme] = useState<ThemeFile | null | undefined>(undefined);
  const [fetchKey, setFetchKey] = useState(0);
  const themesChanged = useThemeFilesStore((s) => s.version);

  const loadThemes = useCallback(() => {
    listThemes().then(setThemes).catch(() => showError("Failed to load themes"));
  }, []);
  useEffect(() => { loadThemes(); }, [loadThemes, themesChanged]);

  useEffect(() => {
    void readTheme(themeId).then(setTheme);
  }, [themeId, fetchKey, themesChanged]);

  const defaults = useMemo(
    () => (theme === undefined ? {} : effectiveThemeDefaults(theme, settings)),
    [theme, settings],
  );
  // Before the stylesheet's colours are filled in.
  const ownDefaults = useMemo(() => ownDefaultsOf(theme, settings), [theme, settings]);
  // Which of those follow a variable, and which: `{ gauge: { gauge_color: "accent" } }`.
  const follows = useMemo(() => followedVariables(theme?.element_defaults), [theme]);
  const variables = useMemo(() => (theme ? theme.variables ?? {} : null), [theme]);
  const refetch = useCallback(() => setFetchKey((k) => k + 1), []);
  return { id: themeId, themes, loadThemes, defaults, ownDefaults, follows, variables, refetch };
}
