/**
 * What the Browse tab draws: each plugin catalog's plugins under the
 * catalog's name, and what a card says about the plugin installed under its
 * ID.
 */
import type { CatalogPlugin, InstalledPlugin, PluginCatalog } from "../../api/pluginClient";

export interface CatalogSection {
  catalog: PluginCatalog;
  /** Its plugins that pass the search and the category filter. */
  plugins: CatalogPlugin[];
  /** Why it could not be fetched, when there is no copy of it to show. */
  error: string | null;
}

/** The catalogs that have something to show, in their order: each one that
 *  lists a plugin or could not be fetched. `shown` is `listed` after the
 *  search and the category filter. */
export function catalogSections(
  catalogs: PluginCatalog[],
  listed: CatalogPlugin[],
  shown: CatalogPlugin[],
): CatalogSection[] {
  const sections: CatalogSection[] = [];
  for (const catalog of catalogs) {
    const lists = listed.some((p) => p.catalog === catalog.id);
    if (!lists && !catalog.error) continue;
    sections.push({
      catalog,
      plugins: shown.filter((p) => p.catalog === catalog.id),
      error: lists ? null : catalog.error,
    });
  }
  return sections;
}

/** Why nothing at all could be listed: the request for the catalogs failed
 *  (`requestError`), or every catalog that has something to show failed. */
export function nothingListedBecause(
  sections: CatalogSection[],
  requestError: string | null,
): string | null {
  if (sections.length === 0) return requestError;
  return sections.every((s) => s.error) ? sections[0].error : null;
}

/** What is installed under a listed plugin's ID: this catalog's plugin
 *  ("this"), a plugin that came from somewhere else ("other"), or nothing.
 *  Two plugins with one ID cannot both be installed, and the installed one is
 *  updated only from its own catalog. */
export function installedAs(
  plugin: CatalogPlugin,
  installed: InstalledPlugin | undefined,
): "this" | "other" | "none" {
  if (!installed) return "none";
  return installed.catalog === plugin.catalog ? "this" : "other";
}
