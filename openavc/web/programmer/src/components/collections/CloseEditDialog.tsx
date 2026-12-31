/**
 * What is asked before a collection that is open to be changed is closed: to
 * drop its changes, or, before it is saved, what there is to know first, and
 * where else it can go when the driver it is in could not do what it does.
 */
import type { CollectionSave, LeftOut, LookFirst, Stays } from "../../api/collectionsClient";
import { cancelEdit, saveEdit, saveEditAsMine } from "../../store/collectionEdits";
import { isPageGone, openEdits } from "../../store/openEdits";
import { useCollectionsStore, type Closing } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import { Modal } from "../shared/Modal";
import { Staying } from "./AddedCollections";
import { NotForDriver } from "./AddToDriverDialog";
import { Offers } from "./SaveContents";
import styles from "./collections.module.css";

const stay = () => useCollectionsStore.setState({ closing: null });

export function CloseEditDialog() {
  const closing = useCollectionsStore((s) => s.closing);
  if (!closing) return null;
  if (closing.refused) return <NotInItsDriver closing={closing} refused={closing.refused} />;
  return closing.look ? <BeforeSaving closing={closing} look={closing.look} /> : <BeforeDropping closing={closing} />;
}

/** One that is in a driver, changed to do something the driver does not. */
function NotInItsDriver({ closing, refused }: { closing: Closing; refused: NonNullable<Closing["refused"]> }) {
  return (
    <ConfirmDialog
      title={`${closing.name} cannot go back in its driver like this`}
      message={(
        <div className={styles.stack}>
          <NotForDriver {...refused} />
          <div>Change that and save again, or save this one to your own collections. The one in the driver then stays as it was.</div>
        </div>
      )}
      cancelLabel="Keep editing" confirmLabel="Save to my collections"
      onCancel={stay} onConfirm={() => void saveEditAsMine(closing)}
    />
  );
}

const PAGE_GONE = "The page its controls were on was deleted, so it can only be closed.";

function BeforeDropping({ closing }: { closing: Closing }) {
  const { id, name, stays } = closing;
  const isGone = useProjectStore((s) => openEdits(s.project, []).some((edit) => edit.id === id && isPageGone(edit, s.project)));
  return (
    <ConfirmDialog
      title={`Drop your changes to ${name}?`}
      message={(
        <div className={styles.stack}>
          <div>{isGone && `${PAGE_GONE} `}The collection stays as it was before you opened it.</div>
          <StaysHere stays={stays} />
        </div>
      )}
      cancelLabel="Keep editing" confirmLabel="Drop changes" destructive
      onCancel={stay} onConfirm={() => void cancelEdit(closing, true)}
    />
  );
}

function BeforeSaving({ closing, look }: { closing: Closing; look: LookFirst }) {
  const { name, also, asMine } = closing;
  const save = (clash: CollectionSave["clash"]) => void saveEdit(closing, { look, also, clash, as_mine: asMine });
  return (
    <Modal onClose={stay} label={`Save ${name}`} initialFocus="button[data-cancel]"
      panelStyle={{ width: "min(520px, 92vw)", padding: "var(--space-xl)" }}>
      <div className={styles.window}>
        <h3 style={{ fontSize: "var(--font-size-lg)" }}>Save {name}</h3>
        <div className={styles.scroll}>
          <Lines title="Before you save it" lines={look.news} />
          <Offers offers={look.offers} also={also} onAlso={(taken) => useCollectionsStore.setState({ closing: { ...closing, also: taken } })} />
          <Lines title="Not saved with it" lines={look.left_out} />
          <StaysHere stays={look.stays} />
        </div>
        {look.changed_since && (
          <div className={styles.notice} role="alert">{name} was changed after you opened it here. Save yours as a new collection, or replace the changed one.</div>
        )}
        <div className={styles.actions}>
          <button data-cancel className={styles.button} onClick={stay}>Keep editing</button>
          {look.changed_since && <button className={styles.button} onClick={() => save("replace")}>Replace it</button>}
          {look.changed_since
            ? <button className={styles.primary} onClick={() => save("keep_both")}>Save as a new one</button>
            : <button className={styles.primary} onClick={() => save("")}>Save collection</button>}
        </div>
      </div>
    </Modal>
  );
}

function Lines({ title, lines }: { title: string; lines: LeftOut[] }) {
  if (lines.length === 0) return null;
  return (
    <div className={styles.stack}>
      <div className={styles.heading}>{title}</div>
      <ul className={styles.lines}>{lines.map(({ where, why }) => <li key={`${where} ${why}`}>{where}: {why}</li>)}</ul>
    </div>
  );
}

/** What does not go with it, being used by something else here. */
function StaysHere({ stays }: { stays: Stays[] }) {
  if (stays.length === 0) return null;
  return (
    <div className={styles.stack}>
      <div>Something else in this project uses these, so they stay in it and work there from now on:</div>
      <Staying stays={stays} />
    </div>
  );
}
