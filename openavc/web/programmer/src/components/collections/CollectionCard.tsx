/**
 * One collection on the Collections tab: its picture, what it is, Add, and a
 * menu to edit, rename, describe, download or delete it. Its face drags onto the
 * page (views/ui-builder/usePaletteDrop.ts); it is for the pointer alone, Add
 * being what the keyboard reaches.
 */
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useDraggable } from "@dnd-kit/core";
import { Cable, Download, FileCode, MoreHorizontal, Pencil, Plus, Tag, Trash2, Zap } from "lucide-react";
import * as api from "../../api/collectionsClient";
import type { CollectionSummary } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { editCollection, showEdit } from "../../store/collectionEdits";
import { editOf } from "../../store/openEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { showError } from "../../store/toastStore";
import { AnchoredMenu } from "../shared/AnchoredMenu";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import { CollectionPicture } from "./CollectionPicture";
import { DescribeDialog } from "./DescribeDialog";
import { driversOf, holdsWords } from "./words";
import styles from "./collections.module.css";

const PICTURE_HEIGHT = 110;

export interface CollectionCardProps {
  collection: CollectionSummary;
  /** Why its controls cannot go on the page on screen; unset when they can. */
  refusal?: string;
  onAdd: () => void;
  /** Add it, choosing first what it connects to. */
  onChoose: () => void;
}

export function CollectionCard({ collection, refusal, onAdd, onChoose }: CollectionCardProps) {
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
        {drivers && <div className={styles.muted}>Made with {drivers}</div>}
        {collection.description && <div className={styles.muted}>{collection.description}</div>}
      </div>
      <div className={styles.foot}>
        <button className={styles.primary} onClick={onAdd} onKeyDown={notWhileHeld} disabled={!!refusal} title={refusal}>
          <Plus size={14} /> Add
        </button>
        <CardMenu collection={collection} onChoose={refusal || !drivers ? undefined : onChoose} />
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

const OPEN_NOW = "You are editing it in this project. Saving that later makes a new collection. ";

function CardMenu({ collection, onChoose }: { collection: CollectionSummary; onChoose?: () => void }) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState<"menu" | "describe" | "delete" | null>(null);
  const close = () => setOpen(null);
  const { id, name } = collection;
  const isOpen = useProjectStore((s) => !!editOf(s.project, id));

  const download = () => {
    close();
    api.downloadCollection(id, name).catch((e) => showError(`${name} could not be downloaded: ${parseApiError(e)}`));
  };
  const remove = () => {
    close();
    api.deleteCollection(id)
      .then(() => useCollectionsStore.getState().load())
      .catch((e) => showError(`${name} could not be deleted: ${parseApiError(e)}`));
  };

  return (
    <>
      <button
        ref={trigger}
        className={styles.icon}
        onClick={() => setOpen(open === "menu" ? null : "menu")}
        aria-label={`More for ${name}`}
        aria-haspopup="menu"
        aria-expanded={open === "menu"}
      >
        <MoreHorizontal size={16} />
      </button>
      {open === "menu" && (
        <AnchoredMenu anchorRef={trigger} onClose={close}>
          {onChoose && (
            <button className={styles.menuRow} onClick={() => { close(); onChoose(); }}><Cable size={14} /> Choose devices, then add</button>
          )}
          <button className={styles.menuRow} onClick={() => { close(); void editCollection(collection); }}><Pencil size={14} /> Edit</button>
          <button className={styles.menuRow} onClick={() => setOpen("describe")}><Tag size={14} /> Rename or describe</button>
          <button className={styles.menuRow} onClick={download}><Download size={14} /> Download</button>
          <button className={`${styles.menuRow} ${styles.danger}`} onClick={() => setOpen("delete")}><Trash2 size={14} /> Delete</button>
        </AnchoredMenu>
      )}
      {open === "describe" && <DescribeDialog collection={collection} onClose={close} />}
      {open === "delete" && (
        <ConfirmDialog
          title={`Delete ${name}?`}
          message={`${isOpen ? OPEN_NOW : ""}It is removed from this system. Projects it was added to keep everything it brought.`}
          confirmLabel="Delete"
          destructive
          onConfirm={remove}
          onCancel={close}
        />
      )}
    </>
  );
}
