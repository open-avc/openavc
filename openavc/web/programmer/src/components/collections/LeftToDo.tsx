/**
 * What collections have brought that a person is not done with, first on the
 * Collections tab, since a control that does nothing gives no sign of it: what
 * is not connected yet, what the devices it is on would not do, and what only a
 * person can tell works.
 */
import type { AddedCollection, ToCheck } from "../../api/collectionsClient";
import { markChecked, showAdded, showPart } from "../../store/collectionChanges";
import { useCollectionsStore } from "../../store/collectionsStore";
import { whereItIs } from "./words";
import styles from "./collections.module.css";

export function LeftToDo({ added }: { added: AddedCollection[] }) {
  const open = added.filter((one) => one.waiting.length + one.problems.length + one.to_check.length > 0);
  if (open.length === 0) return null;
  return (
    <div className={styles.notice} data-testid="left-to-do">
      <div className={styles.name}>Left to do</div>
      {open.map((one) => <InOne key={one.id} one={one} />)}
    </div>
  );
}

function InOne({ one }: { one: AddedCollection }) {
  return (
    <div className={styles.stack}>
      <button className={styles.show} onClick={() => showAdded(one)} title="Show it">
        <div className={styles.name}>{one.name}</div>
        <div className={styles.muted}>{whereItIs(one)}</div>
      </button>
      {one.can_connect && <ToConnect one={one} />}
      {byNote(one.problems).map((about) => <Note key={about[0].note} about={about} />)}
      {byNote(one.to_check).map((about) => (
        <Note key={about[0].note} about={about} onDone={() => void markChecked(one, about)} />
      ))}
    </div>
  );
}

/** What can be chosen in one window, for all of it that is left. */
function ToConnect({ one }: { one: AddedCollection }) {
  return (
    <div className={styles.todo}>
      {one.waiting.length > 0 && (
        <div>
          Not connected yet:
          <ul className={styles.lines}>{one.waiting.map((choice) => <li key={choice.key}>{choice.name}</li>)}</ul>
        </div>
      )}
      <button className={styles.primary} onClick={() => useCollectionsStore.getState().startConnecting(one)}>Connect…</button>
    </div>
  );
}

/** One note, and each part of the project it is about. */
function Note({ about, onDone }: { about: ToCheck[]; onDone?: () => void }) {
  return (
    <div className={styles.todo}>
      <div>{about[0].note}</div>
      <div className={styles.row}>
        {about.map((part, i) => part.kind
          ? <button key={i} className={styles.link} onClick={() => showPart(part)} title="Show it">{part.name}</button>
          : <span key={i} className={styles.muted}>{part.name}</span>)}
        {onDone && <button className={styles.button} onClick={onDone} title="Take this off the list">Done</button>}
      </div>
    </div>
  );
}

/** The same said of several is said once. */
function byNote(all: ToCheck[]): ToCheck[][] {
  const notes = [...new Set(all.map((one) => one.note))];
  return notes.map((note) => all.filter((one) => one.note === note));
}
