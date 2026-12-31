/**
 * Over the page, macro or script that is open while it is part of a collection
 * being changed: which one, what else is in it, and Save and Cancel.
 */
import { askToDrop, cancelEdit, editWith, partsOf, saveEdit, showPartOf, type OpenEdit, type PartOfEdit } from "../../store/collectionEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import styles from "./collections.module.css";

interface EditBarProps {
  kind: PartOfEdit["kind"];
  id: string | null | undefined;
  /** The editor holds a change the system does not have. */
  unsaved?: boolean;
}

export function EditBar({ kind, id, unsaved = false }: EditBarProps) {
  const project = useProjectStore((s) => s.project);
  const edit = editWith(project, kind, id);
  if (!edit) return null;
  const parts = partsOf(edit, project);
  return (
    <div className={styles.editBar} role="region" aria-label="Editing a collection">
      <div className={styles.editing}>
        <div className={styles.name}>Editing the collection {edit.name}</div>
        <TheRest parts={parts} open={(part) => part.kind === kind && part.id === id} />
      </div>
      <Close edit={edit} unsaved={unsaved} />
    </div>
  );
}

function Close({ edit, unsaved }: { edit: OpenEdit; unsaved: boolean }) {
  return (
    <>
      <button className={styles.button} onClick={() => (unsaved ? askToDrop(edit) : void cancelEdit(edit))}>Cancel</button>
      <button
        className={styles.primary} disabled={unsaved} title={unsaved ? "Save the script first" : undefined}
        onClick={() => void saveEdit(edit)}
      >
        Save collection
      </button>
    </>
  );
}

/** What else is in it, each to go to, and that none of it runs by itself. */
function TheRest({ parts, open }: { parts: PartOfEdit[]; open: (part: PartOfEdit) => boolean }) {
  const rest = parts.filter((part) => !open(part));
  const runs = parts.some(({ kind }) => kind !== "page");
  return (
    <div className={`${styles.muted} ${styles.row}`}>
      {rest.length > 0 && <span>Also in it:</span>}
      {rest.map((part) => (
        <button key={`${part.kind} ${part.id}`} className={styles.link} onClick={() => showPartOf(part)}>{part.called}</button>
      ))}
      {runs && <span>Nothing in it starts by itself while you edit.</span>}
    </div>
  );
}

/** What is asked before one is closed. */
export function CloseEditDialog() {
  const closing = useCollectionsStore((s) => s.closing);
  if (!closing) return null;
  const stay = () => useCollectionsStore.setState({ closing: null });
  const { name, without } = closing;
  if (!without) {
    return (
      <ConfirmDialog
        title={`Drop your changes to ${name}?`}
        message="The collection stays as it was before you opened it."
        cancelLabel="Keep editing" confirmLabel="Drop changes" destructive
        onCancel={stay} onConfirm={() => void cancelEdit(closing, true)}
      />
    );
  }
  return (
    <ConfirmDialog
      title={`Save ${name} without these?`}
      message={<ul className={styles.lines}>{without.map(({ where, why }) => <li key={`${where} ${why}`}>{where}: {why}</li>)}</ul>}
      cancelLabel="Keep editing" confirmLabel="Save without them"
      onCancel={stay} onConfirm={() => void saveEdit(closing, true)}
    />
  );
}
