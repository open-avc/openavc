/** The name of the catalog an installed plugin came from, when it has one. */
export function catalogNameOf(
  installed: { id: string; catalog_name?: string }[],
  pluginId: string,
): string | undefined {
  for (const plugin of installed) {
    if (plugin.id === pluginId) return plugin.catalog_name;
  }
  return undefined;
}

/**
 * The address guests reach a plugin's guest pages at, for its Guest URL: its
 * short address, or the long one when its problem record says the short one
 * was not set up. Null when it declares no short address, or when its guest
 * addresses were not set up at all.
 */
export function guestUrlPath(plugin: {
  plugin_id: string;
  guest_alias?: string;
  problems?: Record<string, string>;
}): string | null {
  if (!plugin.guest_alias || plugin.problems?.guest_routes) return null;
  if (plugin.problems?.guest_alias) return `/api/plugins/${plugin.plugin_id}/guest`;
  return `/${plugin.guest_alias}`;
}

/**
 * Whether a plugin is incompatible with the current platform.
 *
 * The backend always computes the truthful `compatible` flag for every
 * discovered plugin (openavc/core/plugin_loader.py `is_platform_compatible`),
 * but it only sets `status === "incompatible"` for plugins listed in the
 * project that the loader actually tried to start. A discovered-but-unstarted
 * incompatible plugin therefore carries `compatible: false` with some other
 * status, so the badge / banner / Enable gating must read `compatible` —
 * falling back to the status string only when the flag is somehow absent.
 *
 * Callers still check `status === "missing"` first, so a not-installed plugin
 * keeps its own "missing" treatment even when this also returns true.
 */
export function isPluginIncompatible(plugin: {
  compatible?: boolean;
  status?: string;
}): boolean {
  if (typeof plugin.compatible === "boolean") return !plugin.compatible;
  return plugin.status === "incompatible";
}

const WARNING = "var(--color-warning, #f59e0b)";
const ERROR = "var(--color-error)";

/** How a plugin's status dot looks in the Installed list. */
export interface StatusDotLook {
  color: string;
  title: string;
  /** A triangle for a plugin that cannot run as installed here. */
  triangle: boolean;
}

const STATUS_DOTS = new Map<string, StatusDotLook>([
  ["running", { color: "var(--color-success)", title: "Running", triangle: false }],
  ["error", { color: ERROR, title: "Error", triangle: false }],
  ["load_failed", { color: ERROR, title: "Did not load", triangle: true }],
  ["missing", { color: WARNING, title: "Not installed", triangle: true }],
]);
const INCOMPATIBLE_DOT: StatusDotLook = { color: "#f97316", title: "Incompatible platform", triangle: true };
const STOPPED_DOT: StatusDotLook = { color: "var(--text-muted)", title: "Stopped", triangle: false };

/**
 * A plugin's status dot: its status's own look, or, for any other status,
 * incompatible or stopped. An incompatible plugin's dot is always a
 * triangle (`incompatible` is `isPluginIncompatible`).
 */
export function statusDotLook(status: string, incompatible: boolean): StatusDotLook {
  const isIncompat = incompatible || status === "incompatible";
  const look = STATUS_DOTS.get(status) ?? (isIncompat ? INCOMPATIBLE_DOT : STOPPED_DOT);
  return isIncompat ? { ...look, triangle: true } : look;
}

/** The mark after a plugin's version in the Installed list, and its color. */
export interface ListMark {
  suffix: string;
  color: string;
}

const LIST_MARKS = new Map<string, ListMark>([
  ["missing", { suffix: " (not installed)", color: WARNING }],
  ["load_failed", { suffix: " (did not load)", color: ERROR }],
]);

const INCOMPATIBLE_MARK: ListMark = { suffix: " (incompatible)", color: WARNING };
const NEEDS_ATTENTION_MARK: ListMark = { suffix: " (needs attention)", color: WARNING };
const NO_MARK: ListMark = { suffix: "", color: "var(--text-muted)" };

/** A plugin's mark in the Installed list: missing or did not load by its
 *  status, else incompatible, else needs attention (its install left a
 *  dependency unmet), else none. */
export function listMark(status: string, incompatible: boolean, needsAttention = false): ListMark {
  const mark = LIST_MARKS.get(status);
  if (mark) return mark;
  if (incompatible) return INCOMPATIBLE_MARK;
  return needsAttention ? NEEDS_ATTENTION_MARK : NO_MARK;
}
