/**
 * One collection on the Collections tab: its picture, what it is, Add, and its
 * menu (CollectionMenu.tsx). One with controls drags onto the page by its face
 * (views/ui-builder/usePaletteDrop.ts), which is for the pointer alone, Add
 * being what the keyboard reaches. A whole page is added as a page of its own,
 * so there is nowhere to drag it, and its button says so, a driver's being an
 * example page.
 */
import type { KeyboardEvent } from "react";
import { useDraggable } from "@dnd-kit/core";
import { Plus } from "lucide-react";
import type { CollectionSummary, DriverCollections } from "../../api/collectionsClient";
import { showEdit } from "../../store/collectionEdits";
import { editOf } from "../../store/openEdits";
import { useProjectStore } from "../../store/projectStore";
import { CollectionFace } from "./CollectionFace";
import { CollectionMenu } from "./CollectionMenu";
import { Misfits } from "./Misfits";
import { addWords, CHANGED_HERE, driversOf, whatItIs } from "./words";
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
  const isPlaced = collection.counts.control > 0;
  const drag = useDraggable({
    id: `collection-${collection.id}`,
    data: { source: "collection", collection },
    disabled: !!refusal || !isPlaced,
  });
  const drivers = driversOf(collection.devices);
  return (
    <div className={styles.card} data-testid="collection-card">
      <div
        ref={drag.setNodeRef}
        {...drag.listeners}
        data-drag-face
        className={isPlaced ? `${styles.face} ${styles.placed}` : styles.face}
        style={{ opacity: drag.isDragging ? 0.4 : 1 }}
        title={refusal ?? (isPlaced ? "Drag onto the page" : undefined)}
      >
        <CollectionFace collection={collection} height={PICTURE_HEIGHT} />
        <div className={styles.name}>{collection.name}</div>
        <WhatItIs collection={collection} isDrivers={!!home} drivers={home ? "" : drivers} />
      </div>
      <Misfits collection={collection} />
      <div className={styles.foot}>
        <button className={styles.primary} onClick={onAdd} onKeyDown={notWhileHeld} disabled={!!refusal} title={refusal}>
          <Plus size={14} /> {addWords(collection, !!home)}
        </button>
        <CollectionMenu collection={collection} home={home} onChoose={refusal || !drivers ? undefined : onChoose} />
      </div>
      <BeingEdited id={collection.id} />
    </div>
  );
}

/** What is in it, the drivers it was made with when they are to be said, and what its author says of it. */
function WhatItIs({ collection, isDrivers, drivers }: { collection: CollectionSummary; isDrivers: boolean; drivers: string }) {
  return (
    <>
      <div className={styles.muted}>{whatItIs(collection, isDrivers)}</div>
      {drivers && <div className={styles.muted}>Made with {drivers}</div>}
      {collection.description && <div className={styles.muted}>{collection.description}</div>}
      {collection.changed_here && <div className={styles.muted}>{CHANGED_HERE}</div>}
    </>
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
