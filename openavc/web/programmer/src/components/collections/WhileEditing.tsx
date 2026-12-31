/**
 * What the rest of the Programmer says while a collection is open to be
 * changed: the mark on its page's tab, and in a window that replaces the
 * project or saves a copy of it, what becomes of the changes.
 */
import { useState, type ReactNode } from "react";
import { Package } from "lucide-react";
import { editWith, openEdits, type OpenEdit } from "../../store/openEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import styles from "./collections.module.css";

/** Those that are open. */
function useOpenEdits(): OpenEdit[] {
  const project = useProjectStore((s) => s.project);
  const open = useCollectionsStore((s) => s.open);
  return openEdits(project, open);
}

/** The collection a page is the working page of. */
export function useEditOn(): (page: string) => OpenEdit | undefined {
  const edits = useOpenEdits();
  return (page) => editWith(edits, "page", page);
}

/** On the tab of such a page. */
export function EditedMark({ edit }: { edit: OpenEdit }) {
  return (
    <span title={`The collection ${edit.name}, open to be changed`} style={{ display: "flex", flexShrink: 0 }}>
      <Package size={11} style={{ color: "var(--accent)" }} />
    </span>
  );
}

const namesOf = (edits: OpenEdit[]) => edits.map(({ name }) => name).join(", ");

/** What becomes of what is open: it goes with a project that is `replaced`, and into a copy that is saved. */
export function OpenEditNote({ replaced = false }: { replaced?: boolean }) {
  const edits = useOpenEdits();
  if (edits.length === 0) return null;
  return (
    <div className={styles.notice} role="alert" style={{ marginBottom: "var(--space-md)", fontSize: "var(--font-size-sm)" }}>
      {replaced
        ? `You are still editing the collection ${namesOf(edits)}, and your changes to it are not saved. To keep them, cancel here and save the collection first.`
        : `You are still editing the collection ${namesOf(edits)}. The page you are editing it on is saved in the project too, unless you save or cancel the collection first.`}
    </div>
  );
}

/** Asks before something that opens another project without a window of its own, while a collection is open. */
export function useAskFirst(called: string, go: () => void): { start: () => void; asking: ReactNode } {
  const [isAsking, setAsking] = useState(false);
  const isOpen = useOpenEdits().length > 0;
  const close = () => setAsking(false);
  return {
    start: () => (isOpen ? setAsking(true) : go()),
    asking: isAsking && (
      <ConfirmDialog
        title={`${called}?`} message={<OpenEditNote replaced />} confirmLabel={`${called} anyway`} destructive
        onCancel={close} onConfirm={() => { close(); go(); }}
      />
    ),
  };
}
