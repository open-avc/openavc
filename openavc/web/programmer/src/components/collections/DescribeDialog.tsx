/** Rename a collection, or say what it is for. */
import { useState } from "react";
import * as api from "../../api/collectionsClient";
import type { CollectionSummary } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { useCollectionsStore } from "../../store/collectionsStore";
import { Dialog } from "../shared/Dialog";
import { InlineError } from "../shared/InlineError";
import styles from "./collections.module.css";

export function DescribeDialog({ collection, onClose }: { collection: CollectionSummary; onClose: () => void }) {
  const [name, setName] = useState(collection.name);
  const [description, setDescription] = useState(collection.description);
  const [failure, setFailure] = useState<string | null>(null);

  const save = async () => {
    try {
      await api.describeCollection(collection.id, name.trim(), description.trim());
    } catch (e) {
      setFailure(parseApiError(e));
      return;
    }
    await useCollectionsStore.getState().load();
    onClose();
  };

  return (
    <Dialog title="Rename or describe" onClose={onClose}>
      <form className={styles.window} onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <NameFields name={name} onName={setName} description={description} onDescription={setDescription} />
        <InlineError message={failure} />
        <div className={styles.actions}>
          <button type="button" className={styles.button} onClick={onClose}>Cancel</button>
          <button type="submit" className={styles.primary} disabled={!name.trim()}>Save</button>
        </div>
      </form>
    </Dialog>
  );
}

export interface NameFieldsProps {
  name: string;
  onName: (name: string) => void;
  description: string;
  onDescription: (description: string) => void;
}

/** What a collection is called and what it is for, as it is saved and after. */
export function NameFields({ name, onName, description, onDescription }: NameFieldsProps) {
  return (
    <div className={styles.stack}>
      <label>
        <div className={styles.label}>Name</div>
        <input className={styles.input} value={name} maxLength={100} onChange={(e) => onName(e.target.value)} />
      </label>
      <label>
        <div className={styles.label}>Description (optional)</div>
        <textarea
          className={styles.input}
          rows={3}
          value={description}
          maxLength={2000}
          onChange={(e) => onDescription(e.target.value)}
        />
      </label>
    </div>
  );
}
