/**
 * The page a driver comes with, offered where a device on it is added: its
 * picture, what it is, and one press or a tick that adds it for that device and
 * opens it in the UI Builder. Nothing is there for a driver without one, once
 * it is in the project, or when something here does not work with the driver as
 * it is installed. It is always on the Collections tab.
 *
 * A driver with several has its first offered.
 */
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Plus } from "lucide-react";
import type { CollectionSummary } from "../../api/collectionsClient";
import type { ProjectConfig } from "../../api/types";
import { addCollection } from "../../store/collectionChanges";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { CollectionFace } from "./CollectionFace";
import { addWords, isWholePage } from "./words";
import styles from "./collections.module.css";

const PICTURE_HEIGHT = 170;
const SMALL_PICTURE_HEIGHT = 122;

/** The page to offer with a device on this driver. */
function useExamplePage(driverId: string): CollectionSummary | undefined {
  useEffect(() => { void useCollectionsStore.getState().load(); }, []);
  const page = useCollectionsStore((s) => (
    s.drivers.find((one) => one.driver === driverId)?.collections.find((one) => isWholePage(one) && one.misfits.length === 0)
  ));
  const isHere = useProjectStore((s) => !!page && isInProject(s.project, page.id));
  return isHere ? undefined : page;
}

/** Whether a page that came from the collection is in the project. */
function isInProject(project: ProjectConfig | null, collection: string): boolean {
  const pages = new Set(project?.ui.pages.map(({ id }) => id));
  return (project?.added_collections ?? []).some((one) => (
    one.collection === collection && !one.editing && Object.keys(one.parts.page ?? {}).some((id) => pages.has(id))
  ));
}

/** Add it connected to the device, and open it. */
function addFor(page: CollectionSummary, driverId: string, deviceId: string) {
  const role = page.devices.find(({ driver }) => driver === driverId);
  const answers = role ? { [`device:${role.id}`]: deviceId } : {};
  return addCollection(page, { page: "", container: "" }, { answers, opens: true });
}

/** Under the line that says a device was added. */
export function ExamplePageOffer({ deviceId = "" }: { deviceId?: string }) {
  const driverId = useProjectStore((s) => s.project?.devices.find(({ id }) => id === deviceId)?.driver ?? "");
  const page = useExamplePage(driverId);
  const busy = useCollectionsStore((s) => s.busy !== null);
  if (!page) return null;
  return (
    <Example page={page} height={PICTURE_HEIGHT}>
      <button className={`${styles.primary} ${styles.addExample}`} disabled={busy} onClick={() => void addFor(page, driverId, deviceId)}>
        <Plus size={14} /> {addWords(page, true)}
      </button>
    </Example>
  );
}

/** The choice of it on the form a device is added with: what to show there,
 *  and, once the device is in the project, adding the page when it was ticked.
 *  A copy of a device has no choice of it. */
export function useExampleChoice(driverId: string, isCopy: boolean) {
  const page = useExamplePage(isCopy ? "" : driverId);
  const [ticked, setTicked] = useState("");
  const isAsked = useRef(false);
  const wanted = page?.id === ticked ? page : undefined;
  return {
    choice: page && <ExampleChoice page={page} isTicked={!!wanted} onTick={(on) => setTicked(on ? page.id : "")} />,
    // Once, however often what follows the form says it is closed.
    addWanted: async (deviceId: string) => {
      if (!wanted || isAsked.current) return;
      isAsked.current = true;
      await addFor(wanted, driverId, deviceId);
    },
  };
}

function ExampleChoice({ page, isTicked, onTick }: { page: CollectionSummary; isTicked: boolean; onTick: (on: boolean) => void }) {
  const heading = useId();
  return (
    <section aria-labelledby={heading} className={styles.exampleChoice}>
      <div id={heading} className={styles.formHeading}>Example page</div>
      <Example page={page} height={SMALL_PICTURE_HEIGHT}>
        <label className={styles.tick}>
          <input type="checkbox" checked={isTicked} onChange={(e) => onTick(e.target.checked)} />
          Add this page
        </label>
      </Example>
    </section>
  );
}

function Example({ page, height, children }: { page: CollectionSummary; height: number; children: ReactNode }) {
  return (
    <div className={styles.example}>
      <div className={styles.examplePicture} style={{ width: Math.round(height * 1.6) }}>
        <CollectionFace collection={page} height={height} />
      </div>
      <div className={styles.exampleWords}>
        <div className={styles.exampleName}>{page.name}</div>
        {page.description && <div>{page.description}</div>}
        {children}
      </div>
    </div>
  );
}
