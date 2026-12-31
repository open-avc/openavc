/**
 * The menu of one collection: to edit, rename, describe, download, copy or
 * remove it. One that is in a driver is copied to your own, one of your own
 * into a driver, and one its driver came with put back as it was.
 */
import { useRef, useState } from "react";
import { Cable, Cpu, Download, MoreHorizontal, Pencil, Save, Tag, Trash2, Undo2 } from "lucide-react";
import * as api from "../../api/collectionsClient";
import type { CollectionSave, CollectionSummary, DriverCollections } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { editCollection } from "../../store/collectionEdits";
import { saveAsMine } from "../../store/driverCollections";
import { editOf } from "../../store/openEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { showError } from "../../store/toastStore";
import { AnchoredMenu } from "../shared/AnchoredMenu";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import { AddToDriverDialog } from "./AddToDriverDialog";
import { DescribeDialog } from "./DescribeDialog";
import { NameTaken } from "./NameTaken";
import { PutBackDialog } from "./PutBackDialog";
import styles from "./collections.module.css";

export interface CollectionMenuProps {
  collection: CollectionSummary;
  /** The driver it is in; unset for one of your own. */
  home?: DriverCollections;
  /** Add it, choosing first what it connects to; unset where it cannot be added. */
  onChoose?: () => void;
}

type Open = "menu" | "describe" | "delete" | "driver" | "taken" | "back" | null;

export function CollectionMenu({ collection, home, onChoose }: CollectionMenuProps) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState<Open>(null);
  const close = () => setOpen(null);
  const { name } = collection;
  const saveMine = async (clash: CollectionSave["clash"] = "") => {
    close();
    const done = await saveAsMine(collection, clash);
    if (done.is === "taken") setOpen("taken");
    if (done.is === "refused") showError(`${name} was not saved: ${done.why}`);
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
          <Rows collection={collection} home={home} onChoose={onChoose} onOpen={setOpen} onSaveMine={() => void saveMine()} />
        </AnchoredMenu>
      )}
      <Window open={open} collection={collection} home={home} onClose={close} />
      {open === "taken" && <NameTaken what={name} onAnswer={(clash) => void saveMine(clash)} onCancel={close} />}
    </>
  );
}

/** The window a row of the menu opened. */
function Window({ open, collection, home, onClose }: Pick<CollectionMenuProps, "collection" | "home"> & { open: Open; onClose: () => void }) {
  switch (open) {
    case "describe": return <DescribeDialog collection={collection} onClose={onClose} />;
    case "driver": return <AddToDriverDialog collection={collection} onClose={onClose} />;
    case "delete": return <Removing collection={collection} home={home} onClose={onClose} />;
    case "back": return home ? <PutBackDialog home={home} one={collection} onClose={onClose} /> : null;
    default: return null;
  }
}

interface RowsProps extends CollectionMenuProps {
  /** Go on to a window, or to none. */
  onOpen: (next: Open) => void;
  onSaveMine: () => void;
}

function Rows({ collection, home, onChoose, onOpen, onSaveMine }: RowsProps) {
  const { id, name } = collection;
  const canChange = home?.can_change ?? true;
  const download = () => {
    onOpen(null);
    api.downloadCollection(id, name).catch((e) => showError(`${name} could not be downloaded: ${parseApiError(e)}`));
  };
  return (
    <>
      {onChoose && <Row icon={Cable} says="Choose devices, then add" onClick={() => { onOpen(null); onChoose(); }} />}
      {canChange && <ToChange collection={collection} onOpen={onOpen} />}
      {home
        ? <Row icon={Save} says="Save to my collections" onClick={onSaveMine} />
        : <Row icon={Cpu} says="Add to a driver" onClick={() => onOpen("driver")} />}
      <Row icon={Download} says="Download" onClick={download} />
      {canChange && <Row icon={Trash2} says={home ? "Remove from the driver" : "Delete"} danger onClick={() => onOpen("delete")} />}
    </>
  );
}

/** The rows that change it, for one that can be. */
function ToChange({ collection, onOpen }: Pick<RowsProps, "collection" | "onOpen">) {
  return (
    <>
      <Row icon={Pencil} says="Edit" onClick={() => { onOpen(null); void editCollection(collection); }} />
      <Row icon={Tag} says="Rename or describe" onClick={() => onOpen("describe")} />
      {collection.changed_here && <Row icon={Undo2} says="Use the one it came with" onClick={() => onOpen("back")} />}
    </>
  );
}

function Row({ icon: Icon, says, danger = false, onClick }: { icon: typeof Tag; says: string; danger?: boolean; onClick: () => void }) {
  return <button className={danger ? `${styles.menuRow} ${styles.danger}` : styles.menuRow} onClick={onClick}><Icon size={14} /> {says}</button>;
}

const OPEN_NOW = "You are editing it in this project. Saving that later makes a new collection. ";
const PROJECTS_KEEP = "Projects it was added to keep everything it brought.";

function Removing({ collection: { id, name }, home, onClose }: Pick<CollectionMenuProps, "collection" | "home"> & { onClose: () => void }) {
  const isOpen = useProjectStore((s) => !!editOf(s.project, id));
  const remove = () => {
    onClose();
    api.deleteCollection(id)
      .then(() => useCollectionsStore.getState().load())
      .catch((e) => showError(`${name} could not be ${home ? "removed" : "deleted"}: ${parseApiError(e)}`));
  };
  const from = home ? `the ${home.name} driver on this system` : "this system";
  return (
    <ConfirmDialog
      title={home ? `Remove ${name} from ${home.name}?` : `Delete ${name}?`}
      message={`${isOpen ? OPEN_NOW : ""}It is removed from ${from}. ${PROJECTS_KEEP}`}
      confirmLabel={home ? "Remove" : "Delete"}
      destructive
      onConfirm={remove}
      onCancel={onClose}
    />
  );
}
