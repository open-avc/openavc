/**
 * The windows of collections, drawn once for the whole app: Save as
 * collection, which the UI Builder, a macro and a script each open, the
 * questions an add asks and those left for later, what is asked before one
 * that was edited is closed, and the wait while the server changes the project.
 */
import { useEffect, useState } from "react";
import { useCollectionsStore } from "../../store/collectionsStore";
import { Modal } from "../shared/Modal";
import { AddCollectionDialog } from "./AddCollectionDialog";
import { ConnectCollectionDialog } from "./ConnectCollectionDialog";
import { CloseEditDialog } from "./EditBar";
import { SaveCollectionDialog } from "./SaveCollectionDialog";

export function CollectionDialogs() {
  const saving = useCollectionsStore((s) => s.saving);
  const adding = useCollectionsStore((s) => s.adding);
  const connecting = useCollectionsStore((s) => s.connecting);
  const busy = useCollectionsStore((s) => s.busy);
  const { stopSaving, stopAdding, stopConnecting } = useCollectionsStore.getState();
  return (
    <>
      {saving && <SaveCollectionDialog saving={saving} onClose={stopSaving} />}
      {adding && <AddCollectionDialog pending={adding} onClose={stopAdding} />}
      {connecting && <ConnectCollectionDialog one={connecting} onClose={stopConnecting} />}
      <CloseEditDialog />
      {busy && <Busy doing={busy} />}
    </>
  );
}

/** How long a change may take before the screen says it is under way. */
const SAY_AFTER_MS = 400;

/** Holds every edit back while the server changes the project: one made
 *  meanwhile would be made on the project as it was. It has the focus from the
 *  start, unseen, so a key pressed again does nothing. */
function Busy({ doing }: { doing: string }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SAY_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <Modal
      label={doing}
      overlayStyle={{ cursor: "progress", ...(slow ? {} : { background: "transparent" }) }}
      panelStyle={{ padding: "var(--space-xl)", opacity: slow ? 1 : 0 }}
    >
      {doing}…
    </Modal>
  );
}
