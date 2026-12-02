/**
 * Pure helpers behind a plugin's own page (PluginPageFrame.tsx): where the
 * page's file is served, what its frame is granted, the plugin's own state it
 * is shown, the IDE's theme as it is told, and when its token is fetched again.
 */

import type { PluginExtension } from "../../api/restClient";
import { compileStatePattern, pluginNamespace } from "./pluginExtensionHelpers";

/** The file a `page` view names (`PAGE_FILE_RE` in
 *  core/plugin_extension_rules.py, which holds this copy to it): a relative
 *  path to an .html file in the plugin's folder. The IDE loads no other. */
const PAGE_FILE = /^(?:[A-Za-z0-9_][A-Za-z0-9_.-]*\/)*[A-Za-z0-9_][A-Za-z0-9_.-]*\.html$/;

/** Where a page view's file is served from, under the API's base path; null
 *  when the view names no file the IDE shows. */
export function pageSource(ext: PluginExtension, apiBase: string): string | null {
  if (!ext.page || !PAGE_FILE.test(ext.page)) return null;
  return `${apiBase}/plugins/${encodeURIComponent(ext.plugin_id)}/files/${ext.page}`;
}

/** The frame's `sandbox`: scripts always, then what the view was served,
 *  which the server has already cut down to what a frame may ask for. */
export function pageSandbox(ext: PluginExtension): string {
  return ["allow-scripts", ...(ext.sandbox_permissions ?? [])].join(" ");
}

/** The frame's `allow`, or undefined when the view asks for no feature. */
export function pageAllow(ext: PluginExtension): string | undefined {
  const features = ext.allow_features ?? [];
  return features.length ? features.join("; ") : undefined;
}

/** The plugin's own state a page is shown: the keys its `state_pattern`
 *  matches, or every key in the plugin's namespace when it names none. */
export function ownState(
  state: Record<string, unknown>,
  ext: PluginExtension,
): Record<string, unknown> {
  const pattern = compileStatePattern(ext.state_pattern || `${pluginNamespace(ext.plugin_id)}*`);
  if (!pattern) return {};
  return Object.fromEntries(Object.entries(state).filter(([key]) => pattern.test(key)));
}

/** What changed between two readings of that state, as the page is told it:
 *  each key with its new value, and null for a key that is gone. */
export function stateChanges(
  before: Record<string, unknown>,
  after: Record<string, unknown>,
): Array<[string, unknown]> {
  const changed = Object.entries(after).filter(
    ([key, value]) => !(key in before) || before[key] !== value,
  );
  const gone = Object.keys(before)
    .filter((key) => !(key in after))
    .map((key): [string, unknown] => [key, null]);
  return [...changed, ...gone];
}

/** The IDE's theme variables a page is told (styles/tokens.css, which
 *  tests/test_plugin_extension_rules.py holds this list to): its colours,
 *  its corner radius and its type. */
export const IDE_THEME_VARIABLES = [
  "--bg-base", "--bg-surface", "--bg-elevated", "--bg-hover", "--bg-selected",
  "--text-primary", "--text-secondary", "--text-muted", "--text-on-accent",
  "--accent", "--accent-hover", "--accent-dim", "--accent-bg", "--accent-bg-hover",
  "--color-success", "--color-warning", "--color-error", "--color-info",
  "--color-success-bg", "--color-warning-bg", "--color-error-bg", "--color-info-bg",
  "--border-color", "--border-radius",
  "--font-family", "--font-mono", "--font-size-sm", "--font-size-base", "--font-size-lg",
] as const;

/** The theme on the IDE now, as a page is told it: each variable's value as
 *  the document draws it, and which scheme (`dark` or `light`) it is. */
export function ideTheme(): { theme: Record<string, string>; scheme: string } {
  const drawn = getComputedStyle(document.documentElement);
  const theme: Record<string, string> = {};
  for (const name of IDE_THEME_VARIABLES) theme[name] = drawn.getPropertyValue(name).trim();
  return { theme, scheme: document.documentElement.dataset.theme || "dark" };
}

/** How long before a token's end the page is handed the next one. */
const REFRESH_AHEAD_MS = 5 * 60 * 1000;
/** The longest a browser timer waits; a later one fires at once. */
const LONGEST_TIMER_MS = 2 ** 31 - 1;

/** How long to wait before fetching the page's next token: until five
 *  minutes before this one ends, at least a second, and never longer than a
 *  browser timer can wait. `expiresAt` is in seconds, as the server says it. */
export function refreshDelay(expiresAt: number, nowMs: number): number {
  const wait = expiresAt * 1000 - REFRESH_AHEAD_MS - nowMs;
  return Math.min(Math.max(wait, 1000), LONGEST_TIMER_MS);
}
