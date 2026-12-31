/**
 * The collections of a driver on its page under Devices, Drivers, Installed:
 * what it has and where to add it to a page, putting one in, and what the
 * driver library has that is not here.
 */
import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import type { CollectionSummary, DriverCollections } from "../../api/collectionsClient";
import type { InstalledDriver } from "../../api/types";
import { showBuilderTab } from "../../store/builderSidebarStore";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { devicesOnDriver } from "../shared/driverInUse";
import { AddToDriverDialog } from "./AddToDriverDialog";
import { CollectionMenu } from "./CollectionMenu";
import { GetCollections, useToGet } from "./GetCollections";
import { Misfits } from "./Misfits";
import { PutBackDialog } from "./PutBackDialog";
import { Unusable } from "./Unusable";
import { CHANGED_HERE, holdsWords } from "./words";
import styles from "./collections.module.css";

const WHAT = "A collection is a set of ready-made controls, or a whole page, that everyone who has this driver can add to a project.";

export interface DriverCollectionsSectionProps {
  driver: { id: string; name: string };
  /** The driver as it is installed here; null for one that came with OpenAVC or a plugin. */
  installed: InstalledDriver | null;
}

export function DriverCollectionsSection({ driver, installed }: DriverCollectionsSectionProps) {
  const home = useCollectionsStore((s) => s.drivers.find((one) => one.driver === driver.id));
  useEffect(() => { void useCollectionsStore.getState().load(); }, []);
  const offer = useToGet().get(driver.id);
  const isEmpty = !home?.collections.length;
  if (!installed && isEmpty) return null;
  return (
    <div className={styles.stack}>
      {isEmpty ? <div className={styles.label}>{offer ? "" : "None yet. "}{WHAT}</div> : <Where driver={driver.id} />}
      {home && <Held home={home} />}
      <GetCollections offer={offer} isFirst={isEmpty} />
      {home && <PutBack home={home} />}
      {installed && <AddOne driver={driver} />}
    </div>
  );
}

/** Where to add them to a page, which is only while a device here is on the driver. */
function Where({ driver }: { driver: string }) {
  const isUsed = useProjectStore((s) => devicesOnDriver(s.project?.devices, driver).length > 0);
  if (!isUsed) return <div className={styles.label}>Once a device in this project uses this driver, you can add them to a page from the Collections tab in the UI Builder.</div>;
  return (
    <div className={styles.row}>
      <span className={styles.label} style={{ margin: 0 }}>You can add them to a page from the Collections tab in the UI Builder.</span>
      <button className={styles.link} onClick={() => showBuilderTab("collections")}>Show them there</button>
    </div>
  );
}

function Held({ home }: { home: DriverCollections }) {
  return (
    <>
      {home.collections.map((collection) => <InDriver key={collection.id} collection={collection} home={home} />)}
      {home.unusable.map((file) => <Unusable key={file.id} {...file} canDelete={home.can_change} />)}
    </>
  );
}

function AddOne({ driver }: { driver: { id: string; name: string } }) {
  const [isAdding, setAdding] = useState(false);
  return (
    <div>
      <button className={styles.button} onClick={() => setAdding(true)}><Plus size={14} /> Add a collection to this driver</button>
      {isAdding && <AddToDriverDialog driver={driver} onClose={() => setAdding(false)} />}
    </div>
  );
}

function InDriver({ collection, home }: { collection: CollectionSummary; home: DriverCollections }) {
  return (
    <div>
      <div className={styles.inDriver}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className={styles.name}>{collection.name}</div>
          <div className={styles.muted}>{holdsWords(collection.counts)}{collection.description && `. ${collection.description}`}</div>
          {collection.changed_here && <div className={styles.muted}>{CHANGED_HERE}</div>}
        </div>
        <CollectionMenu collection={collection} home={home} />
      </div>
      <Misfits collection={collection} />
    </div>
  );
}

/** For one with some that were changed or removed here. */
function PutBack({ home }: { home: DriverCollections }) {
  const [isAsking, setAsking] = useState(false);
  const { can_change: canChange, changed_here: names } = home;
  if (names.length === 0 || !canChange) return null;
  return (
    <div>
      <span className={styles.muted}>You changed or removed {names.join(", ")}. </span>
      <button className={styles.link} onClick={() => setAsking(true)}>Use the {names.length === 1 ? "one" : "ones"} it came with</button>
      {isAsking && <PutBackDialog home={home} onClose={() => setAsking(false)} />}
    </div>
  );
}
