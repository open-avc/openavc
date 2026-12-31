/**
 * The collections of a driver on its page under Devices, Drivers, Installed:
 * what it has, putting one in, and what the driver library has that is not here.
 */
import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import type { CollectionSummary, DriverCollections } from "../../api/collectionsClient";
import type { InstalledDriver } from "../../api/types";
import { haveAsTheyCame } from "../../store/driverCollections";
import { useCollectionsStore } from "../../store/collectionsStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import { AddToDriverDialog } from "./AddToDriverDialog";
import { CollectionMenu } from "./CollectionMenu";
import { GetCollections, useToGet } from "./GetCollections";
import { Misfits } from "./Misfits";
import { Unusable } from "./Unusable";
import { holdsWords } from "./words";
import styles from "./collections.module.css";

const WHAT = "A collection is a set of ready-made controls, or a whole page, that everyone who has this driver can add to a project.";
const WHERE = "Add one to a page in the UI Builder, on the Collections tab.";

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
      <div className={styles.label}>{isEmpty ? `${offer ? "" : "None yet. "}${WHAT}` : WHERE}</div>
      {home && <Held home={home} />}
      <GetCollections offer={offer} isFirst={isEmpty} />
      {home && <PutBack home={home} />}
      {installed && <AddOne driver={driver} />}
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
      <button className={styles.button} onClick={() => setAdding(true)}><Plus size={14} /> Add a collection</button>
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
  if (home.as_they_came || !home.can_change) return null;
  return (
    <div>
      <span className={styles.muted}>You changed or removed some of what this driver came with. </span>
      <button className={styles.link} onClick={() => setAsking(true)}>Use the ones it came with</button>
      {isAsking && (
        <ConfirmDialog
          title={`Use the collections ${home.name} came with?`}
          message="Those you changed or removed are put back as they came, and your changes to them are lost. The ones you added stay, and so does what projects already have."
          confirmLabel="Use the ones it came with" destructive
          onConfirm={() => { setAsking(false); void haveAsTheyCame({ id: home.driver, name: home.name }); }} onCancel={() => setAsking(false)}
        />
      )}
    </div>
  );
}
