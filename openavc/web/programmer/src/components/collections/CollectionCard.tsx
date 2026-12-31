/**
 * One collection on the Collections tab: its picture, what it is, Add, and its
 * menu (CollectionMenu.tsx). Its face drags onto the page
 * (views/ui-builder/usePaletteDrop.ts); it is for the pointer alone, Add
 * being what the keyboard reaches.
 */
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useDraggable } from "@dnd-kit/core";
import { FileCode, Plus, Zap } from "lucide-react";
import type { CollectionSummary, DriverCollections } from "../../api/collectionsClient";
import { showEdit } from "../../store/collectionEdits";
import { editOf } from "../../store/openEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { CollectionMenu } from "./CollectionMenu";
import { CollectionPicture } from "./CollectionPicture";
import { Misfits } from "./Misfits";
import { CHANGED_HERE, driversOf, holdsWords } from "./words";
import styles from "./collections.module.css";

const PICTURE_HEIGHT = 110;

export interface CollectionCardProps {
  collection: CollectionSummary;
  /** The driver it is in; unset for one of your own. */
  home?: DriverCollections;
  /** Why its controls cannot go on the page on screen; unset when they can. */
  refusal?: string;
  onAdd: () => void;
  /** Add it, choosing first what it connects to. */
  onChoose: () => void;
}

export function CollectionCard({ collection, home, refusal, onAdd, onChoose }: CollectionCardProps) {
  const drag = useDraggable({
    id: `collection-${collection.id}`,
    data: { source: "collection", collection },
    disabled: !!refusal,
  });
  const drivers = driversOf(collection.devices);
  return (
    <div className={styles.card} data-testid="collection-card">
      <div
        ref={drag.setNodeRef}
        {...drag.listeners}
        data-drag-face
        className={styles.face}
        style={{ opacity: drag.isDragging ? 0.4 : 1 }}
        title={refusal ?? "Drag onto the page"}
      >
        <Face collection={collection} />
        <div className={styles.name}>{collection.name}</div>
        <div className={styles.muted}>{holdsWords(collection.counts)}</div>
        {drivers && !home && <div className={styles.muted}>Made with {drivers}</div>}
        {collection.description && <div className={styles.muted}>{collection.description}</div>}
        {collection.changed_here && <div className={styles.muted}>{CHANGED_HERE}</div>}
      </div>
      <Misfits collection={collection} />
      <div className={styles.foot}>
        <button className={styles.primary} onClick={onAdd} onKeyDown={notWhileHeld} disabled={!!refusal} title={refusal}>
          <Plus size={14} /> Add
        </button>
        <CollectionMenu collection={collection} home={home} onChoose={refusal || !drivers ? undefined : onChoose} />
      </div>
      <BeingEdited id={collection.id} />
    </div>
  );
}

/** Says that it is open to be changed, and goes to it. */
function BeingEdited({ id }: { id: string }) {
  const project = useProjectStore((s) => s.project);
  const edit = editOf(project, id);
  if (!edit) return null;
  return (
    <button className={`${styles.link} ${styles.beingEdited}`} onClick={() => showEdit(edit)}>Being edited. Show it</button>
  );
}

/** A key held down presses the button again and again, and each press adds one. */
const notWhileHeld = (e: KeyboardEvent) => {
  if (e.repeat) e.preventDefault();
};

/** Its picture, read and drawn while the card is in view; a sign of what it
 *  is when there is nothing to see. */
function Face({ collection }: { collection: CollectionSummary }) {
  const { ref, seen } = useSeen();
  const contents = useCollectionsStore((s) => s.contents[collection.version]);
  const drawn = collection.counts.page + collection.counts.control > 0;

  useEffect(() => {
    // Without its picture the card still says what it is.
    if (seen && drawn) useCollectionsStore.getState().loadContents(collection).catch(() => undefined);
  }, [seen, drawn, collection]);

  if (!drawn) {
    const Sign = collection.counts.macro > 0 ? Zap : FileCode;
    return <div className={styles.pictureBox} style={{ height: 40 }}><Sign size={18} /></div>;
  }
  return (
    <div ref={ref} className={styles.pictureBox} style={{ minHeight: 40 }}>
      {seen && contents && <CollectionPicture drawing={contents} spans={contents.spans} height={PICTURE_HEIGHT} />}
    </div>
  );
}

/** Whether it is on screen, or close to it: each picture is a panel of its
 *  own, too much to keep for a long list. */
function useSeen() {
  const ref = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(typeof IntersectionObserver === "undefined");
  useEffect(() => {
    if (!ref.current || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(([entry]) => setSeen(entry.isIntersecting), { rootMargin: "300px" });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return { ref, seen };
}
