/**
 * Over the canvas while the page on it is a collection that is open to be
 * changed: which one, where the rest of it is, and Save and Cancel.
 */
import { cancelEdit, editOnPage, saveEdit, type OpenEdit } from "../../store/collectionEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import styles from "./collections.module.css";

export function EditBar({ page }: { page: string | undefined }) {
  const project = useProjectStore((s) => s.project);
  const edit = editOnPage(project, page);
  if (!edit) return null;
  const elsewhere = whereTheRestIs(edit);
  return (
    <div className={styles.editBar} role="region" aria-label="Editing a collection">
      <div className={styles.editing}>
        <div className={styles.name}>Editing the collection {edit.name}</div>
        {elsewhere && <div className={styles.muted}>{elsewhere}</div>}
      </div>
      <button className={styles.button} onClick={() => void cancelEdit(edit)}>Cancel</button>
      <button className={styles.primary} onClick={() => void saveEdit(edit)}>Save collection</button>
    </div>
  );
}

/** Where its macros and scripts are changed, empty for one with none. */
function whereTheRestIs({ parts }: OpenEdit): string {
  const found = [{ kind: "macro", many: "macros", view: "Macros" }, { kind: "script", many: "scripts", view: "Code" }]
    .filter(({ kind }) => Object.keys(parts[kind] ?? {}).length > 0);
  if (found.length === 0) return "";
  const what = found.map(({ many }) => many).join(" and ");
  return `Its ${what} are under ${found.map(({ view }) => view).join(" and ")} until you save or cancel. They do not start by themselves while you edit.`;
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
