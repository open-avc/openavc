/**
 * The Builder's copy of how the panel draws a theme's element defaults
 * (web/panel/modules/theme.js `drawnDefaults`; tests/test_builder_paint_mirror.py
 * holds the two to the same answers). A default that names a theme variable,
 * `var(name)`, is that variable as the panel draws it: the variables given,
 * with the stylesheet's own under them for any they leave out. A CSS custom
 * property (a `var()` naming one that starts with two dashes) is the browser's
 * and stays as written, and a name that is no variable is no default, so the
 * control draws its own. Every other value is kept as it is.
 *
 * `followedVariable` is the variable a default names, so a field showing the
 * colour drawn can say what it follows (`followedLabel`: the name the Theme
 * Studio gives that variable).
 */
import { THEME_VALUES } from "../../api/themeValues.gen";
import type { UIPage } from "../../api/types";
import { THEME_TOKENS } from "./themeTokens";

/** A theme value that names a variable, `var(name)`, the name its group. */
const VARIABLE_REFERENCE = /^var\(([^)]+)\)$/;

/** What the panel's stylesheet draws for each variable a theme leaves out. */
const STYLESHEET_OWN: Record<string, unknown> = Object.fromEntries(
  THEME_VALUES.variables.map((v) => [v.name, v.fallback]),
);

/** The Theme section's name for each of its tokens. */
const TOKEN_LABELS: Record<string, string> = Object.fromEntries(THEME_TOKENS.map((t) => [t.key, t.label]));

type Named = Record<string, unknown>;

/** What a theme gives each control type, by type. */
export type ThemeDefaults = Record<string, Named>;

/** What the theme a page is drawn in gives each control type; null is what is on every page. */
export type ThemeDefaultsOn = (page: UIPage | null) => ThemeDefaults;

function namedValues(value: unknown): Named | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Named) : null;
}

/** The theme variable a value names, or null: a CSS custom property and every other value name none. */
export function followedVariable(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const name = value.match(VARIABLE_REFERENCE)?.[1].trim();
  return name && !name.startsWith("--") ? name : null;
}

/** What a field says a default follows: the Theme section's name for the variable, else the variable. */
export function followedLabel(variable: string): string {
  return TOKEN_LABELS[variable] ?? variable;
}

/** The variables as the panel draws them: the stylesheet's own, with every one `variables` sets over them. */
function drawnVariables(variables: unknown): Named {
  const drawn: Named = { ...STYLESHEET_OWN };
  for (const [name, value] of Object.entries(namedValues(variables) ?? {})) {
    if (value != null && value !== "") drawn[name] = value;
  }
  return drawn;
}

/** One default as the panel draws it: undefined for a name that is no variable. */
export function drawnValue(value: unknown, variables: unknown): unknown {
  const name = followedVariable(value);
  if (name === null) return value;
  return drawnVariables(variables)[name] ?? undefined;
}

/** A type's defaults as the panel draws them, against the variables it draws with. */
export function drawnDefaults(defaults: unknown, variables: unknown): Named {
  const drawn = drawnVariables(variables);
  const out: Named = {};
  for (const [key, value] of Object.entries(namedValues(defaults) ?? {})) {
    const name = followedVariable(value);
    if (name === null) out[key] = value;
    else if (drawn[name] != null) out[key] = drawn[name];
  }
  return out;
}

/** Every type's defaults as the panel draws them (`drawnDefaults`), by type. */
export function drawnElementDefaults(elementDefaults: unknown, variables: unknown): ThemeDefaults {
  const out: ThemeDefaults = {};
  for (const [type, defaults] of Object.entries(namedValues(elementDefaults) ?? {})) {
    out[type] = drawnDefaults(defaults, variables);
  }
  return out;
}

/** Each type's keys whose default follows a variable, and the variable: `{ gauge: { gauge_color: "accent" } }`. */
export function followedVariables(elementDefaults: unknown): Record<string, Record<string, string>> {
  const out: Record<string, Record<string, string>> = {};
  for (const [type, defaults] of Object.entries(namedValues(elementDefaults) ?? {})) {
    for (const [key, value] of Object.entries(namedValues(defaults) ?? {})) {
      const name = followedVariable(value);
      if (name !== null) (out[type] ??= {})[key] = name;
    }
  }
  return out;
}
