/**
 * The pages a driver comes with, offered where a device on it is added: the
 * picture of each, what it is, and a press or a tick that adds it for that
 * device and opens it in the UI Builder. Nothing is there for a driver without
 * one, nor of one that is in the project or does not work with the driver as it
 * is installed. They are always on the Collections tab.
 *
 * Most drivers that have one have only the one: its picture is beside its
 * words. Several are side by side, each with a tick, so that any of them are
 * added together.
 */
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { Plus } from "lucide-react";
import type { CollectionSummary } from "../../api/collectionsClient";
import type { ProjectConfig } from "../../api/types";
import { addInTurn } from "../../store/collectionChanges";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { CollectionFace } from "./CollectionFace";
import { isWholePage } from "./words";
import styles from "./collections.module.css";

const PICTURE_HEIGHT = 170;
const SMALL_PICTURE_HEIGHT = 122;
/** As wide as a page is beside its height. */
const pictureWidth = (height: number) => Math.round(height * 1.6);

/** The pages to offer with a device on this driver. */
function useExamplePages(driverId: string): CollectionSummary[] {
  useEffect(() => { void useCollectionsStore.getState().load(); }, []);
  const held = useCollectionsStore((s) => s.drivers.find((one) => one.driver === driverId)?.collections);
  const project = useProjectStore((s) => s.project);
  return useMemo(() => (held ?? []).filter((one) => (
    isWholePage(one) && one.misfits.length === 0 && !isInProject(project, one.id)
  )), [held, project]);
}

/** Whether a page that came from the collection is in the project. */
function isInProject(project: ProjectConfig | null, collection: string): boolean {
  const pages = new Set(project?.ui.pages.map(({ id }) => id));
  return (project?.added_collections ?? []).some((one) => (
    one.collection === collection && !one.editing && Object.keys(one.parts.page ?? {}).some((id) => pages.has(id))
  ));
}

/** Add them connected to the device, and open them. */
function addFor(pages: CollectionSummary[], driverId: string, deviceId: string) {
  return addInTurn(pages.map((page) => {
    const role = page.devices.find(({ driver }) => driver === driverId);
    const answers = role ? { [`device:${role.id}`]: deviceId } : {};
    return [page, { page: "", container: "" }, { answers, opens: true }];
  }));
}

interface Ticks {
  wanted: CollectionSummary[];
  tick: (page: CollectionSummary, on: boolean) => void;
}

/** Which of them are wanted: none to begin with. */
function useTicks(pages: CollectionSummary[]): Ticks {
  const [ticked, setTicked] = useState<string[]>([]);
  return {
    wanted: pages.filter(({ id }) => ticked.includes(id)),
    tick: ({ id }, on) => setTicked((held) => (on ? [...held, id] : held.filter((one) => one !== id))),
  };
}

/** Under the line that says a device was added. */
export function ExamplePageOffer({ deviceId = "" }: { deviceId?: string }) {
  const driverId = useProjectStore((s) => s.project?.devices.find(({ id }) => id === deviceId)?.driver ?? "");
  const pages = useExamplePages(driverId);
  const ticks = useTicks(pages);
  if (pages.length === 0) return null;
  const add = (wanted: CollectionSummary[]) => <AddExamples count={wanted.length} onAdd={() => void addFor(wanted, driverId, deviceId)} />;
  if (pages.length === 1) return <Example page={pages[0]} height={PICTURE_HEIGHT}>{add(pages)}</Example>;
  return (
    <div>
      <Examples pages={pages} height={PICTURE_HEIGHT} ticks={ticks} />
      {add(ticks.wanted)}
    </div>
  );
}

function AddExamples({ count, onAdd }: { count: number; onAdd: () => void }) {
  const busy = useCollectionsStore((s) => s.busy !== null);
  return (
    <button className={`${styles.primary} ${styles.addExample}`} disabled={busy || count === 0} onClick={onAdd}>
      <Plus size={14} /> {count > 1 ? `Add ${count} example pages` : "Add example page"}
    </button>
  );
}

/** The choice of them on the form a device is added with: what to show there,
 *  and, once the device is in the project, adding those that were ticked. A
 *  copy of a device has no choice of them. */
export function useExampleChoice(driverId: string, isCopy: boolean) {
  const pages = useExamplePages(isCopy ? "" : driverId);
  const ticks = useTicks(pages);
  const isAsked = useRef(false);
  return {
    choice: pages.length > 0 && <ExampleChoice pages={pages} ticks={ticks} />,
    // Once, however often what follows the form says it is closed.
    addWanted: async (deviceId: string) => {
      if (ticks.wanted.length === 0 || isAsked.current) return;
      isAsked.current = true;
      await addFor(ticks.wanted, driverId, deviceId);
    },
  };
}

function ExampleChoice({ pages, ticks }: { pages: CollectionSummary[]; ticks: Ticks }) {
  const heading = useId();
  const [page, ...others] = pages;
  return (
    <section aria-labelledby={heading} className={styles.exampleChoice}>
      <div id={heading} className={styles.formHeading}>{others.length > 0 ? "Example pages" : "Example page"}</div>
      {others.length > 0
        ? <Examples pages={pages} height={SMALL_PICTURE_HEIGHT} ticks={ticks} />
        : <Example page={page} height={SMALL_PICTURE_HEIGHT}><Tick page={page} ticks={ticks} /></Example>}
    </section>
  );
}

/** One, its picture beside its words. */
function Example({ page, height, children }: { page: CollectionSummary; height: number; children: ReactNode }) {
  return (
    <div className={styles.example}>
      <div className={styles.examplePicture} style={{ width: pictureWidth(height) }}>
        <CollectionFace collection={page} height={height} />
      </div>
      <div className={styles.exampleWords}>
        <ExampleWords page={page} />
        {children}
      </div>
    </div>
  );
}

/** Several, side by side as far as there is room, each above its words. */
function Examples({ pages, height, ticks }: { pages: CollectionSummary[]; height: number; ticks: Ticks }) {
  return (
    <div className={styles.examples}>
      {pages.map((page) => (
        <div key={page.id} role="group" aria-label={page.name} className={styles.oneOfSeveral} style={{ width: pictureWidth(height) }}>
          <div className={styles.examplePicture}><CollectionFace collection={page} height={height} /></div>
          <ExampleWords page={page} />
          <Tick page={page} ticks={ticks} />
        </div>
      ))}
    </div>
  );
}

function ExampleWords({ page }: { page: CollectionSummary }) {
  return (
    <>
      <div className={styles.exampleName}>{page.name}</div>
      {page.description && <div>{page.description}</div>}
    </>
  );
}

function Tick({ page, ticks }: { page: CollectionSummary; ticks: Ticks }) {
  return (
    <label className={styles.tick}>
      <input type="checkbox" checked={ticks.wanted.includes(page)} onChange={(e) => ticks.tick(page, e.target.checked)} />
      Add this page
    </label>
  );
}
