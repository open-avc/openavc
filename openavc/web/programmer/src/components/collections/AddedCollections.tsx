/**
 * What collections have brought to this project, on the Collections tab: a
 * picker for each thing not connected yet, and Remove for each one added.
 */
import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import * as api from "../../api/collectionsClient";
import type { AddedCollection, TakeOut } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { connectAdded, planRemoval, removeAdded, showAdded } from "../../store/collectionChanges";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { InlineError } from "../shared/InlineError";
import { Modal } from "../shared/Modal";
import { ChoiceList, pickedFor } from "./ChoiceList";
import { useChoices } from "./useChoices";
import styles from "./collections.module.css";

/** What has been added, read again whenever the project is. */
export function useAdded(): AddedCollection[] {
  const generation = useProjectStore((s) => s.loadGeneration);
  const revision = useProjectStore((s) => s.revision);
  useEffect(() => { void useCollectionsStore.getState().loadAdded(); }, [generation, revision]);
  return useCollectionsStore((s) => s.added);
}

/** Everything a collection brought that is still not connected, first on the
 *  tab, since a control that does nothing gives no sign of it. */
export function NotConnected({ added }: { added: AddedCollection[] }) {
  const open = added.filter((one) => one.waiting.length > 0);
  if (open.length === 0) return null;
  return (
    <div className={styles.notice} data-testid="not-connected">
      <div className={styles.name}>Not connected yet</div>
      {open.map((one) => <Waiting key={one.id} one={one} />)}
    </div>
  );
}

function Waiting({ one }: { one: AddedCollection }) {
  const { choices, answers, answer, asking, failure: notAsked } = useChoices(
    one.waiting, (now) => api.addedCollectionWaiting(one.id, now),
  );
  const [failure, setFailure] = useState<string | null>(null);
  const picked = Object.fromEntries(choices.map((c) => [c.key, pickedFor(c, answers)] as const).filter(([, value]) => value));
  const connect = async () => setFailure(await connectAdded(one.id, one.name, picked));

  return (
    <div className={styles.stack}>
      <button className={styles.show} onClick={() => showAdded(one)} title="Show it">
        <div className={styles.muted}>{one.name}. {whereItIs(one)}</div>
      </button>
      <ChoiceList choices={choices} answers={answers} onAnswer={answer} />
      <InlineError message={failure ?? notAsked} />
      <div>
        <button className={styles.primary} onClick={() => void connect()} disabled={asking || Object.keys(picked).length === 0}>
          Connect
        </button>
      </div>
    </div>
  );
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

/** "On Home. Uses East Mixer, Patio (zone 03)." tells one from another added
 *  from the same collection. */
function whereItIs({ pages, uses }: AddedCollection): string {
  return [pages.length > 0 && `On ${pages.join(", ")}.`, uses.length > 0 && `Uses ${uses.join(", ")}.`].filter(Boolean).join(" ");
}

function RemoveDialog({ one, onClose }: { one: AddedCollection; onClose: () => void }) {
  const [plan, setPlan] = useState<TakeOut | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    planRemoval(one.id).then(setPlan, (e) => setFailure(parseApiError(e)));
  }, [one.id]);
  const undoable = useUIBuilderStore((s) => s.undoStack.length > 0);

  const remove = async () => {
    const problem = await removeAdded(one.id, one.name);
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
