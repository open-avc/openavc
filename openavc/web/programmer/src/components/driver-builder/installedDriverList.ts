import { showLastingWarning, showSuccess } from "../../store/toastStore";
import type { CommunityDriver, DriverInfo, InstalledDriver } from "../../api/types";

/** The built-in generic devices, which the Installed list leaves out. */
const GENERIC_IDS = new Set(["generic_tcp", "generic_serial", "generic_http"]);

/** A library file that never registered, as a list entry: named, made and
 *  filed as the catalog has it, else by its file. */
function notLoadedEntry(installed: InstalledDriver, entry: CommunityDriver | undefined): DriverInfo {
  const named = entry ?? { name: installed.name, manufacturer: "", category: "" };
  return {
    id: installed.id,
    name: named.name,
    manufacturer: named.manufacturer,
    category: named.category,
    version: installed.version,
    commands: {},
    config_schema: {},
  };
}

/** What the list shows: every registered driver but the generics, then each
 *  library file that never registered (it failed to import, or was written for
 *  an older OpenAVC), so it can be updated or uninstalled from here. Such a
 *  file is named as the catalog names it, else as the file does. */
export function listedDrivers(
  registered: DriverInfo[],
  installed: InstalledDriver[],
  catalog: CommunityDriver[],
): { drivers: DriverInfo[]; notLoaded: Set<string> } {
  const registeredIds = new Set(registered.map((d) => d.id));
  const catalogById = new Map(catalog.map((d) => [d.id, d]));
  const notLoaded = installed
    .filter((d) => !registeredIds.has(d.id) && !GENERIC_IDS.has(d.id))
    .map((d) => notLoadedEntry(d, catalogById.get(d.id)));
  return {
    drivers: [...registered.filter((d) => !GENERIC_IDS.has(d.id)), ...notLoaded],
    notLoaded: new Set(notLoaded.map((d) => d.id)),
  };
}

/** What a driver page says when the driver keeps an ID a new driver could not
 *  be given (isDriverId); it and its devices go on working under it. */
export const KEPT_ID_TEXT =
  "This driver's ID has characters a new driver's ID cannot use (only lowercase letters, " +
  "digits and underscores). It and its devices keep working under this ID.";

/** What a driver page says above the mistakes in a file that loaded anyway. */
export const LOADED_WITH_NOTICES_TEXT =
  "This driver loaded and devices can use it, but its file has mistakes the Driver Builder " +
  "and Code view would not save. Fix them in the file, or send them to whoever wrote the driver:";

/** What an import says when the driver went in with mistakes in its file
 *  (``extra`` is what else it did, such as bringing collections or
 *  connecting waiting devices). */
export function importedWithNotices(driverId: string, extra: string, notices: string[]): string {
  return (
    `Imported driver "${driverId}"${extra}. Its file has mistakes the Driver Builder ` +
    `and Code view would not save; fix them in the file: ${notices.join("; ")}`
  );
}

/** Say an import went in: a lasting warning naming the mistakes when its
 *  file has some, else a passing success. */
export function announceImport(driverId: string, extra: string, notices: string[]): void {
  if (notices.length > 0) {
    showLastingWarning(importedWithNotices(driverId, extra, notices));
  } else {
    showSuccess(`Imported driver "${driverId}"${extra}`);
  }
}

/** What a driver page says when its file never registered and the server
 *  gave its reason, which is shown beneath it. */
export const NOT_LOADED_WITH_REASON_TEXT =
  "This driver did not load, so devices can't use it. Update it, or uninstall it and " +
  "install it again from Browse Community.";

/** The same, when the server has no reason for it (the file has changed since it was read). */
export const NOT_LOADED_TEXT = `${NOT_LOADED_WITH_REASON_TEXT} The Log has the reason.`;
