/** The collections added to this project, last on the Collections tab, each
 *  with what is left to do in it and Remove. */
import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { AddedCollection, Stays, TakeOut } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { planRemoval, removeAdded, showAdded } from "../../store/collectionChanges";
import { howMuch, things } from "../../store/collectionLeft";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useConnectionStore } from "../../store/connectionStore";
import { useProjectStore } from "../../store/projectStore";
import { InlineError } from "../shared/InlineError";
import { Modal } from "../shared/Modal";
import { childRosterStamp } from "../shared/useLiveChildren";
import { useSettled } from "../shared/useSettled";
import { LeftToDo } from "./LeftToDo";
import { byKind, whereItIs, whichOne } from "./words";
import styles from "./collections.module.css";

/** Moves once the devices that collections were added for have said of more
 *  child entities, or of fewer: what is left to do follows that. */
function useWhatDevicesHave(): string {
  const devices = useCollectionsStore((s) => [...new Set(s.added.flatMap((one) => one.devices))].join("/"));
  const has = useConnectionStore((s) => devices && devices.split("/").map((id) => childRosterStamp(s.liveState, `device.${id}.`)).join("/"));
  return useSettled(has, 400);
}

/** Keeps the list of what has been added as the project is, and its devices
 *  are: read again whenever that is, for the page, the properties, the
 *  Collections tab and what is said over one that is open. */
export function useAddedKept(): void {
  const generation = useProjectStore((s) => s.loadGeneration);
  const revision = useProjectStore((s) => s.revision);
  const some = useProjectStore((s) => (s.project?.added_collections?.length ?? 0) > 0);
  const has = useWhatDevicesHave();
  useEffect(() => {
    if (some || useCollectionsStore.getState().added.length > 0) void useCollectionsStore.getState().loadAdded();
  }, [some, generation, revision, has]);
}

/** Something that is brought into view when it is `open`. */
function useSeenOnce(open: boolean) {
  const shown = useRef<HTMLDivElement>(null);
  useEffect(() => { if (open) shown.current?.scrollIntoView?.({ block: "nearest" }); }, [open]);
  return shown;
}

/** Each collection added to this project, the last one first, with what is left
 *  to do and Remove. Closed, it says only how much there is. Open, it is brought
 *  into view: it comes after every collection there is. */
export function AddedList({ added }: { added: AddedCollection[] }) {
  const open = useCollectionsStore((s) => s.addedOpen);
  const list = useSeenOnce(open);
  const [removing, setRemoving] = useState<AddedCollection | null>(null);
  if (added.length === 0) return null;
  const setOpen = (addedOpen: boolean) => useCollectionsStore.setState({ addedOpen });
  const Arrow = open ? ChevronDown : ChevronRight;
  const left = added.reduce((sum, one) => sum + howMuch(one), 0);
  return (
    <div className={styles.stack} ref={list}>
      <button className={`${styles.link} ${styles.fold}`} onClick={() => setOpen(!open)} aria-expanded={open}>
        <Arrow size={14} style={{ flexShrink: 0 }} /> Added to this project ({added.length})
      </button>
      {!open && <HowMuch left={left} onOpen={() => setOpen(true)} />}
      {open && [...added].reverse().map((one) => <OneAdded key={one.id} one={one} which={whichOne(one, added)} onRemove={() => setRemoving(one)} />)}
      {removing && <RemoveDialog one={removing} onClose={() => setRemoving(null)} />}
    </div>
  );
}

function HowMuch({ left, onOpen }: { left: number; onOpen: () => void }) {
  if (left === 0) return null;
  return <button className={styles.quiet} onClick={onOpen}><span className={styles.mark}>!</span> {things(left)} left to do</button>;
}

function OneAdded({ one, which, onRemove }: { one: AddedCollection; which: string; onRemove: () => void }) {
  return (
    <div>
      <div className={styles.added}>
        <button className={styles.show} onClick={() => showAdded(one)} title="Show it">
          <div className={styles.name}>{one.name}</div>
          <div className={styles.muted}>{whereItIs(one)} {which}</div>
        </button>
        <button className={styles.button} onClick={onRemove}>Remove</button>
      </div>
      <LeftToDo one={one} />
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

  const remove = async () => {
    const problem = await removeAdded(one, changed);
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
      {goes.length === 0 && <div>Everything it brought stays. It is only taken off this list.</div>}
      {goes.length > 0 && <div>These will be removed:</div>}
      {byKind(goes).map(({ title, parts }) => (
        <div key={title}>
          <div className={styles.label}>{title}</div>
          <ul className={styles.lines}>{parts.map(({ name }, i) => <li key={i}>{name}</li>)}</ul>
        </div>
      ))}
      {goes.length > 0 && stays.length > 0 && <div>These stay:</div>}
      <Staying stays={stays} />
    </div>
  );
}

/** What stays in the project, by its kind, each with why. */
export function Staying({ stays }: { stays: Stays[] }) {
  return byKind(stays).map(({ title, parts }) => (
    <div key={title}>
      <div className={styles.label}>{title}</div>
      <ul className={styles.lines}>
        {parts.map(({ name, why }, i) => <li key={i}>{name}<div className={styles.muted}>{why}</div></li>)}
      </ul>
    </div>
  ));
}
