/**
 * Is there a newer catalog version of an installed community driver or of an
 * installed plugin, and can this OpenAVC install it?
 *
 * One answer for every screen that offers Update: Browse Community, Installed
 * Drivers, the device page, the Plugins list and a plugin's own page. A
 * driver's is worked out here from the same two lists (what is installed,
 * what the catalog publishes); a plugin's is the server's update rule
 * (`GET /api/plugins/updates`), read as it stands. Either way no screen can
 * offer an update another one hides, or one the server would refuse.
 */
import { compareSemver, hasUpdate } from "../../api/types";
import type { CommunityDriver, InstalledDriver } from "../../api/types";
import type { PluginUpdate } from "../../api/pluginClient";

export const DRIVER_CATALOG_BASE_URL =
  "https://raw.githubusercontent.com/open-avc/openavc-drivers/main/";

/** The platform release a driver or plugin needs, when this system is older
 * than it.
 *
 * The catalog has always carried the minimum and the server has always
 * enforced it, but nothing showed it: a card rendered a live button and the
 * refusal only arrived as an error after the click. That was a rare case until
 * the `server` -> `openavc` rename, which gated every Python driver in the
 * catalog at once -- so on a 0.24.x box the whole Python half of the library
 * looked installable and none of it was.
 *
 * Returns "" when it is installable, so the caller can treat it as a plain
 * boolean. An unparseable or absent version never blocks: the server is the
 * authority, and this is only here to say so earlier.
 */
export function blockedByPlatform(
  running: string,
  minRequired: string | null | undefined,
): string {
  if (!minRequired || !running) return "";
  try {
    return compareSemver(minRequired, running) > 0 ? minRequired : "";
  } catch {
    return "";
  }
}

/** A newer catalog version of something installed here. */
export interface CatalogUpdate {
  id: string;
  name: string;
  /** "" when the installed copy records no version. */
  installedVersion: string;
  /** The catalog's version. */
  version: string;
  fileUrl: string;
  minPlatformVersion?: string;
  /** The OpenAVC release this version needs, when this system is older. "" = installable. */
  blockedBy: string;
  /** Why this version does not run on this system (a plugin's); absent when it does. */
  notForThisSystem?: string;
}

export function driverUpdate(
  installed: InstalledDriver | undefined,
  entry: CommunityDriver | undefined,
  runningVersion: string,
): CatalogUpdate | null {
  if (!installed || !entry) return null;
  const installedVersion = installed.version ?? "";
  if (!hasUpdate(installedVersion, entry.version)) return null;
  return {
    id: entry.id,
    name: entry.name,
    installedVersion,
    version: entry.version,
    fileUrl: `${DRIVER_CATALOG_BASE_URL}${entry.file}`,
    minPlatformVersion: entry.min_platform_version || undefined,
    blockedBy: blockedByPlatform(runningVersion, entry.min_platform_version),
  };
}

/** Every installed driver with a newer catalog version, by driver id. */
export function driverUpdates(
  installed: InstalledDriver[],
  catalog: CommunityDriver[],
  runningVersion: string,
): Map<string, CatalogUpdate> {
  const byId = new Map(catalog.map((d) => [d.id, d]));
  const updates = new Map<string, CatalogUpdate>();
  for (const d of installed) {
    const update = driverUpdate(d, byId.get(d.id), runningVersion);
    if (update) updates.set(d.id, update);
  }
  return updates;
}

/** Where the library has a driver's collections: beside the driver's own file. */
const collectionsFile = (driverFile: string) => driverFile.replace(/\.[^./]+$/, "_collections.json");

/** The address of an installed driver in the library when that has collections
 * for it which this system has not had: new or changed ones, whose driver is
 * the version that is here. An update of the driver brings them with it, so
 * there is nothing to get while it has one. Null when there is nothing. */
export function collectionsToGet(
  installed: InstalledDriver | undefined,
  entry: CommunityDriver | undefined,
  runningVersion: string,
): string | null {
  if (!installed || !entry) return null;
  const hash = entry.files?.[collectionsFile(entry.file)] ?? installed.collections_hash;
  const isNew = hash !== installed.collections_hash;
  const isForThisOne = entry.version === (installed.version ?? "") && !blockedByPlatform(runningVersion, entry.min_platform_version);
  return isNew && isForThisOne ? `${DRIVER_CATALOG_BASE_URL}${entry.file}` : null;
}

/** A plugin's update as the server's update rule answers it. */
export function pluginUpdate(update: PluginUpdate): CatalogUpdate {
  return {
    id: update.plugin_id,
    name: update.name,
    installedVersion: update.installed_version,
    version: update.version,
    fileUrl: update.file_url,
    minPlatformVersion: update.needs_openavc,
    blockedBy: update.needs_openavc ?? "",
    notForThisSystem: update.not_for_this_system,
  };
}

/** Every installed plugin's update, by plugin id. */
export function pluginUpdates(updates: PluginUpdate[]): Map<string, CatalogUpdate> {
  return new Map(updates.map((u) => [u.plugin_id, pluginUpdate(u)]));
}

/** Whether this system can install it. */
export function installable(update: CatalogUpdate): boolean {
  return !update.blockedBy && !update.notForThisSystem;
}

/** How many of these updates this OpenAVC can install. */
export function installableCount(updates: Map<string, CatalogUpdate>): number {
  let count = 0;
  for (const u of updates.values()) if (installable(u)) count++;
  return count;
}

/** "Update available: v1.5.0 (installed v1.4.3)", without the parenthesis
 * when the installed copy records no version. */
export function updateAvailableText(update: CatalogUpdate, prefix = "Update available"): string {
  const installed = update.installedVersion ? ` (installed v${update.installedVersion})` : "";
  return `${prefix}: v${update.version}${installed}`;
}

/** The count at the top of an installed list: "2 updates available". */
export function updatesAvailableText(count: number): string {
  return `${count} ${count === 1 ? "update" : "updates"} available`;
}
