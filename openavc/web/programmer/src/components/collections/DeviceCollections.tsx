/**
 * Under a device's name: the page its driver comes with, as a picture and one
 * press that adds it for this device, and once it is in the project, where
 * it is. A driver with no whole page has a line that says where its controls
 * are. Not now puts either away for that driver, in this browser.
 */
import { useEffect, useState } from "react";
import { Plus } from "lucide-react";
import type { AddedCollection, CollectionSummary } from "../../api/collectionsClient";
import { showBuilder, showBuilderTab } from "../../store/builderSidebarStore";
import { addCollection, showAdded } from "../../store/collectionChanges";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { showInfo } from "../../store/toastStore";
import { useAddedKept } from "./AddedCollections";
import { CollectionFace } from "./CollectionFace";
import { Misfits } from "./Misfits";
import styles from "./collections.module.css";

const PICTURE_HEIGHT = 150;
const NONE: CollectionSummary[] = [];

export interface DeviceCollectionsProps {
  driverId: string;
  deviceId: string;
}

export function DeviceCollections({ driverId, deviceId }: DeviceCollectionsProps) {
  const collections = useCollectionsStore((s) => s.drivers.find((one) => one.driver === driverId)?.collections) ?? NONE;
  const { isPutAway, putAway } = usePutAway(driverId);
  useEffect(() => { void useCollectionsStore.getState().load(); }, []);
  useAddedKept();
  const page = collections.find(isWholePage);
  const has = usePageOf(page, deviceId);
  const isHeldBack = !useIsKnown(page) || isPutAway;
  const all = <AllOfThem count={collections.length} deviceId={deviceId} />;

  if (has) return <ItsPage {...has}>{all}</ItsPage>;
  if (isHeldBack || collections.length === 0) return null;
  const notNow = <NotNow onPress={putAway} />;
  if (page) return <Offer page={page} device={{ driverId, deviceId }}>{notNow}{all}</Offer>;
  return (
    <div className={`${styles.row} ${styles.ofDevice}`}>
      <span>This driver has {collections.length === 1 ? "a collection" : `${collections.length} collections`} of ready-made controls.</span>
      <ShowInBuilder deviceId={deviceId}>Show in the UI Builder</ShowInBuilder>
      {notNow}
    </div>
  );
}

const isWholePage = ({ counts }: CollectionSummary) => counts.page > 0 && counts.control === 0;

/** The page a collection of the driver's put in this project for the device, while it is there. */
function usePageOf(collection: CollectionSummary | undefined, deviceId: string) {
  const added = useCollectionsStore((s) => s.added);
  const pages = useProjectStore((s) => s.project?.ui.pages);
  const mine = added.filter((one) => one.collection === collection?.id && one.devices.includes(deviceId));
  for (const one of mine) {
    const page = pages?.find(({ id }) => id === one.parts.page?.[0]);
    if (page) return { one, called: page.name };
  }
  return null;
}

/** Whether it is known which devices the ones from this collection are on: the project says only that they are there. */
function useIsKnown(collection: CollectionSummary | undefined): boolean {
  const added = useCollectionsStore((s) => s.added);
  const inProject = useProjectStore((s) => s.project?.added_collections);
  const from = inProject?.filter((one) => one.collection === collection?.id && !one.editing) ?? [];
  return from.every(({ id }) => added.some((one) => one.id === id));
}

function ItsPage({ one, called, children }: { one: AddedCollection; called: string; children: React.ReactNode }) {
  const open = () => { showBuilder(); showAdded(one); };
  return (
    <div className={`${styles.row} ${styles.ofDevice}`}>
      <span>Its ready-made page is in this project: {called}.</span>
      <button className={styles.link} onClick={open}>Open page</button>
      {children}
    </div>
  );
}

function Offer({ page, device, children }: { page: CollectionSummary; device: DeviceCollectionsProps; children: React.ReactNode }) {
  const busy = useCollectionsStore((s) => s.busy !== null);
  return (
    <section className={`${styles.ofDevice} ${styles.offer}`} aria-label="Ready-made page">
      <CollectionFace collection={page} height={PICTURE_HEIGHT} />
      <div className={styles.stack}>
        <div>
          <div className={styles.name}>{page.name}</div>
          <div>A ready-made page for this device. {page.description}</div>
        </div>
        <Misfits collection={page} />
        <div className={styles.row}>
          <button className={styles.primary} disabled={busy} onClick={() => void addFor(page, device)}><Plus size={14} /> Add this page</button>
          {children}
        </div>
      </div>
    </section>
  );
}

/** Add it connected to this device, which is not asked about. */
function addFor(page: CollectionSummary, { driverId, deviceId }: DeviceCollectionsProps) {
  const role = page.devices.find(({ driver }) => driver === driverId);
  return addCollection(page, { page: "", container: "" }, { first: deviceId, answers: role && { [`device:${role.id}`]: deviceId } });
}

function NotNow({ onPress }: { onPress: () => void }) {
  return (
    <button className={styles.button} title="Hide this on devices that use this driver" onClick={onPress}>
      Not now
    </button>
  );
}

function AllOfThem({ count, deviceId }: { count: number; deviceId: string }) {
  return count > 1 ? <ShowInBuilder deviceId={deviceId}>Show all {count} collections in the UI Builder</ShowInBuilder> : null;
}

/** To the Collections tab, where the next one added is for this device before others that are as good. */
function ShowInBuilder({ deviceId, children }: { deviceId: string; children: React.ReactNode }) {
  const show = () => {
    useCollectionsStore.setState({ cameFrom: deviceId });
    showBuilderTab("collections");
  };
  return <button className={styles.link} onClick={show}>{children}</button>;
}

const keyOf = (driver: string) => `openavc-collections-note-${driver}`;

function usePutAway(driver: string) {
  const [pressed, setPressed] = useState("");
  const putAway = () => {
    localStorage.setItem(keyOf(driver), "1");
    setPressed(driver);
    showInfo("Hidden here. It stays on the UI Builder's Collections tab.", 5000);
  };
  return { isPutAway: pressed === driver || localStorage.getItem(keyOf(driver)) === "1", putAway };
}
