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
