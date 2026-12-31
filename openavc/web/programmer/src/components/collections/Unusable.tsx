/** A collection file that cannot be used, why, and a way to be rid of it. */
import { useState } from "react";
import * as api from "../../api/collectionsClient";
import type { UnusableCollection } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { useCollectionsStore } from "../../store/collectionsStore";
import { showError } from "../../store/toastStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import styles from "./collections.module.css";

export interface UnusableProps extends UnusableCollection {
  /** Off for one in a driver that is not this system's to change. */
  canDelete?: boolean;
}

export function Unusable({ id, name, why, canDelete = true }: UnusableProps) {
  const [asking, setAsking] = useState(false);
  const what = name || "A collection file";
  const remove = () => {
    setAsking(false);
    api.deleteCollection(id)
      .then(() => useCollectionsStore.getState().load())
      .catch((e) => showError(`${what} could not be deleted: ${parseApiError(e)}`));
  };
  return (
    <div className={styles.notice}>
      <div className={styles.name}>{what} cannot be used</div>
      <div className={styles.muted}>{why}</div>
      {canDelete && <div><button className={styles.button} onClick={() => setAsking(true)}>Delete</button></div>}
      {asking && (
        <ConfirmDialog
          title={`Delete ${name || "this collection file"}?`}
          message={`${why} Deleted, it is gone from this system for good. Projects it was added to keep everything it brought.`}
          confirmLabel="Delete"
          destructive
          onConfirm={remove}
          onCancel={() => setAsking(false)}
        />
      )}
    </div>
  );
}
