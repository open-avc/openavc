/**
 * What the driver library has for an installed driver that is not here yet,
 * and a button to get it: on the driver's page, on its card in Browse
 * Community and under its name on the Collections tab.
 */
import { useEffect, useMemo, useState } from "react";
import type { CommunityDriver, InstalledDriver } from "../../api/types";
import { useConnectionStore } from "../../store/connectionStore";
import { getFromLibrary } from "../../store/driverCollections";
import { useDriverBuilderStore } from "../../store/driverBuilderStore";
import { collectionsToGet } from "../shared/catalogUpdates";
import styles from "./collections.module.css";

export interface ToGet {
  driver: { id: string; name: string };
  fileUrl: string;
  /** The names of all it has there. */
  names: string[];
}

/** Each installed driver with new or changed collections in the library, by its id. */
export function useToGet(): Map<string, ToGet> {
  const installed = useDriverBuilderStore((s) => s.installedDrivers);
  const catalog = useDriverBuilderStore((s) => s.communityDrivers);
  const version = useConnectionStore((s) => String(s.liveState["system.version"] ?? ""));
  return useMemo(() => {
    const entries = new Map(catalog.map((entry) => [entry.id, entry]));
    const found = installed.map((driver) => toGet(driver, entries.get(driver.id), version));
    return new Map(found.filter((one) => one !== null).map((one) => [one.driver.id, one]));
  }, [installed, catalog, version]);
}

function toGet(driver: InstalledDriver, entry: CommunityDriver | undefined, version: string): ToGet | null {
  const fileUrl = collectionsToGet(driver, entry, version);
  return fileUrl ? { driver: { id: driver.id, name: driver.name }, fileUrl, names: entry?.collections ?? [] } : null;
}

/** Reads what is installed, and the library's list once a session: with no
 *  internet each attempt waits for its time to run out. */
export function useLibraryRead(): void {
  useEffect(() => {
    const store = useDriverBuilderStore.getState();
    if (!store.communityLoaded && !store.communityLoading) void store.loadCommunityDrivers();
    void store.loadInstalledDrivers();
  }, []);
}

/** The line and the button. ``isFirst`` is for a driver with none here yet. */
export function GetCollections({ offer, isFirst }: { offer: ToGet | undefined; isFirst: boolean }) {
  if (!offer) return null;
  return (
    <div className={styles.row}>
      <span className={styles.label} style={{ margin: 0 }}>{isFirst ? firstOnes(offer.names) : "The driver library has new or changed collections for this driver."}</span>
      <GetButton offer={offer} />
    </div>
  );
}

/** ``isLink`` is for the end of a sentence. */
export function GetButton({ offer, isLink = false }: { offer: ToGet; isLink?: boolean }) {
  const [isBusy, setBusy] = useState(false);
  const get = async () => {
    setBusy(true);
    await getFromLibrary(offer.driver, offer.fileUrl);
    setBusy(false);
  };
  return (
    <button className={isLink ? styles.link : styles.primary} disabled={isBusy} title="The driver and its devices keep running" onClick={(e) => { e.stopPropagation(); void get(); }}>
      {isBusy ? "Getting..." : offer.names.length === 1 ? "Get it" : "Get them"}
    </button>
  );
}

const firstOnes = (names: string[]) =>
  `The driver library has ${names.length === 1 ? "a collection" : `${names.length} collections`} for this driver: ${names.join(", ")}.`;
