/**
 * Over the page, macro or script that is open while it is part of a collection
 * being changed: which one, what else is in it, and Save and Cancel.
 */
import { askToDrop, cancelEdit, saveEdit, showPartOf } from "../../store/collectionEdits";
import { editWith, lackedBy, openEdits, partsOf, usesOf, type OpenEdit, type PartOfEdit } from "../../store/openEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import styles from "./collections.module.css";

interface EditBarProps {
  kind: PartOfEdit["kind"];
  id: string | null | undefined;
  /** The editor holds a change the system does not have. */
  unsaved?: boolean;
}

export function EditBar({ kind, id, unsaved = false }: EditBarProps) {
  const project = useProjectStore((s) => s.project);
  const open = useCollectionsStore((s) => s.open);
  const edit = editWith(openEdits(project, open), kind, id);
  if (!edit) return null;
  const parts = partsOf(edit, project);
  return (
    <div className={styles.editBar} role="region" aria-label="Editing a collection">
      <div className={styles.editing}>
        <div className={styles.name}>Editing the collection {edit.name}</div>
        <div className={styles.muted}>
          {whatItIs(kind, usesOf(edit, open).join(", "))}
          {parts.some((part) => part.kind !== "page") && " Nothing in it starts by itself while you edit."}
        </div>
        <NotHere devices={lackedBy(edit, open)} />
        <TheRest parts={parts} open={(part) => part.kind === kind && part.id === id} />
      </div>
      <Close edit={edit} unsaved={unsaved} />
    </div>
  );
}

function whatItIs(kind: PartOfEdit["kind"], uses: string): string {
  if (kind !== "page") return uses && `Connected to ${uses} while you edit.`;
  return `This page is only here while you edit${uses && `, connected to ${uses}`}. It goes away when you save or cancel.`;
}

/** What cannot be done to it in a project without a device it uses. */
function NotHere({ devices }: { devices: string[] }) {
  if (devices.length === 0) return null;
  const [are, one] = devices.length > 1 ? ["are", "them"] : ["is", "one"];
  return (
    <div className={styles.muted}>
      {devices.join(" and ")} {are} not in this project. You can move, rename and restyle everything here. To change
      what a control does on a device, edit this in a project that has {one}.
    </div>
  );
}

function Close({ edit, unsaved }: { edit: OpenEdit; unsaved: boolean }) {
  return (
    <>
      <button className={styles.button} onClick={() => (unsaved ? askToDrop(edit) : void cancelEdit(edit))}>Cancel</button>
      <button
        className={styles.primary} disabled={unsaved} title={unsaved ? "Save the script first" : "Projects that already have it do not change"}
        onClick={() => void saveEdit(edit)}
      >
        Save collection
      </button>
    </>
  );
}

/** What else is in it, each to go to. */
function TheRest({ parts, open }: { parts: PartOfEdit[]; open: (part: PartOfEdit) => boolean }) {
  const rest = parts.filter((part) => !open(part));
  return rest.length > 0 && (
    <div className={`${styles.muted} ${styles.row}`}>
      <span>Also in it:</span>
      {rest.map((part) => (
        <button key={`${part.kind} ${part.id}`} className={styles.link} onClick={() => showPartOf(part)}>{part.called}</button>
      ))}
    </div>
  );
}
