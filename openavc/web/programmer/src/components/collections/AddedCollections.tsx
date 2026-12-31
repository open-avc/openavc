/** The collections added to this project, on the Collections tab, each with Remove. */
import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { AddedCollection, TakeOut } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { planRemoval, removeAdded, showAdded } from "../../store/collectionChanges";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { InlineError } from "../shared/InlineError";
import { Modal } from "../shared/Modal";
import { whereItIs } from "./words";
import styles from "./collections.module.css";

/** What has been added, read again whenever the project is. */
export function useAdded(): AddedCollection[] {
  const generation = useProjectStore((s) => s.loadGeneration);
  const revision = useProjectStore((s) => s.revision);
  useEffect(() => { void useCollectionsStore.getState().loadAdded(); }, [generation, revision]);
  return useCollectionsStore((s) => s.added);
}

/** Each collection added to this project, with Remove. */
export function AddedList({ added }: { added: AddedCollection[] }) {
  const [open, setOpen] = useState(false);
  const [removing, setRemoving] = useState<AddedCollection | null>(null);
  if (added.length === 0) return null;
  const Arrow = open ? ChevronDown : ChevronRight;
  return (
    <div className={styles.stack}>
      <button className={`${styles.link} ${styles.fold}`} onClick={() => setOpen(!open)} aria-expanded={open}>
        <Arrow size={14} style={{ flexShrink: 0 }} /> Added to this project ({added.length})
      </button>
      {open && added.map((one) => (
        <div key={one.id} className={styles.added}>
          <button className={styles.show} onClick={() => showAdded(one)} title="Show it">
            <div className={styles.name}>{one.name}</div>
            <div className={styles.muted}>{whereItIs(one)}</div>
          </button>
          <button className={styles.button} onClick={() => setRemoving(one)}>Remove</button>
        </div>
      ))}
      {removing && <RemoveDialog one={removing} onClose={() => setRemoving(null)} />}
    </div>
  );
}

/** What removing one would do, with what was changed since or without. There is
 *  none while it is worked out again, and nothing is removed until there is. */
function usePlan(id: string, changed: boolean) {
  const [found, setFound] = useState<{ plan: TakeOut; changed: boolean } | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    planRemoval(id, changed).then(
      (plan) => { if (live) setFound({ plan, changed }); },
      (e) => { if (live) setFailure(parseApiError(e)); },
    );
    return () => { live = false; };
  }, [id, changed]);
  return { plan: found?.changed === changed ? found.plan : null, failure, setFailure };
}

function WithChanged({ isOffered, changed, onChange }: { isOffered: boolean; changed: boolean; onChange: (too: boolean) => void }) {
  if (!isOffered) return null;
  return (
    <label className={styles.row}>
      <input type="checkbox" checked={changed} onChange={(e) => onChange(e.target.checked)} />
      Also remove what was changed since it was added
    </label>
  );
}

function RemoveDialog({ one, onClose }: { one: AddedCollection; onClose: () => void }) {
  const [changed, setChanged] = useState(false);
  const { plan, failure, setFailure } = usePlan(one.id, changed);
  const undoable = useUIBuilderStore((s) => s.undoStack.length > 0);

  const remove = async () => {
    const problem = await removeAdded(one.id, one.name, changed);
    if (problem) setFailure(problem);
    else onClose();
  };

  return (
    <Modal onClose={onClose} label={`Remove ${one.name}`} initialFocus="button[data-cancel]"
      panelStyle={{ width: "min(460px, 92vw)", padding: "var(--space-xl)" }}>
      <div className={styles.window}>
        <h3 style={{ fontSize: "var(--font-size-lg)" }}>Remove {one.name}?</h3>
        <div className={styles.muted}>{whereItIs(one)}</div>
        {plan && <Plan {...plan} />}
        <WithChanged isOffered={changed || !!plan?.changed} changed={changed} onChange={setChanged} />
        <div className={styles.muted}>
          This cannot be undone.{undoable && " Changes you made before it can no longer be undone either."}
        </div>
        <InlineError message={failure} />
        <div className={styles.actions}>
          <button data-cancel className={styles.button} onClick={onClose}>Cancel</button>
          <button className={styles.primary} style={{ background: "var(--color-error)" }} onClick={() => void remove()} disabled={!plan}>
            Remove
          </button>
        </div>
      </div>
    </Modal>
  );
}

function Plan({ goes, stays }: TakeOut) {
  return (
    <div className={styles.scroll}>
      {goes.length > 0 && (
        <div>
          <div className={styles.label}>These go</div>
          <ul className={styles.lines}>{goes.map((name, i) => <li key={i}>{name}</li>)}</ul>
        </div>
      )}
      {goes.length === 0 && <div>Nothing it brought can go. It is only taken off this list.</div>}
      {stays.length > 0 && (
        <div>
          <div className={styles.label}>These stay</div>
          <ul className={styles.lines}>
            {stays.map(({ name, why }, i) => <li key={i}>{name} <span className={styles.muted}>{why}</span></li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
