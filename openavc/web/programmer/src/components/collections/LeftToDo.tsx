/**
 * What one collection brought that a person is not done with, under it in the
 * list of what was added: what is not connected yet, what the devices it is on
 * would not do, and what only a person can tell works. What is on a control is
 * on it in the UI Builder too (LeftOnControl.tsx).
 */
import type { AddedCollection, LeftToDo as Item } from "../../api/collectionsClient";
import { markChecked, showPart } from "../../store/collectionChanges";
import { howMuch, type Left } from "../../store/collectionLeft";
import { useCollectionsStore } from "../../store/collectionsStore";
import styles from "./collections.module.css";

export function LeftToDo({ one }: { one: AddedCollection }) {
  if (howMuch(one) === 0) return null;
  return (
    <div className={styles.left} data-testid="left-to-do">
      {one.can_connect && <ToConnect one={one} waiting={one.waiting} />}
      <Notes one={one} left={one} onShow={showPart} />
    </div>
  );
}

/** What can be chosen in one window, for all of it that is left. */
export function ToConnect({ one, waiting }: { one: AddedCollection; waiting: Left["waiting"] }) {
  return (
    <div className={styles.todo}>
      {waiting.length > 0 && (
        <div>
          Not connected yet:
          <ul className={styles.lines}>{waiting.map((choice) => <li key={choice.key}>{choice.name}</li>)}</ul>
        </div>
      )}
      <button className={styles.primary} onClick={() => useCollectionsStore.getState().startConnecting(one)}>Connect…</button>
    </div>
  );
}

/** What does not work, and what a person has to look at, with Done. `onShow`
 *  shows the part of the project a note is about. */
export function Notes({ one, left, onShow }: {
  one: AddedCollection; left: Pick<Left, "problems" | "to_check">; onShow?: (part: Item) => void;
}) {
  return (
    <>
      {byNote(left.problems).map((about) => <Note key={about[0].note} about={about} onShow={onShow} />)}
      {byNote(left.to_check).map((about) => (
        <Note key={about[0].note} about={about} onShow={onShow} onDone={() => void markChecked(one, about)} />
      ))}
    </>
  );
}

/** One note, and each part of the project it is about. */
function Note({ about, onShow, onDone }: { about: Item[]; onShow?: (part: Item) => void; onDone?: () => void }) {
  return (
    <div className={styles.todo}>
      <div>{about[0].note}</div>
      <div className={styles.row}>
        {onShow && about.map((part, i) => part.kind
          ? <button key={i} className={styles.link} onClick={() => onShow(part)} title="Show it">{part.name}</button>
          : <span key={i} className={styles.muted}>{part.name}</span>)}
        {onDone && <button className={styles.button} onClick={onDone} title="Take this off the list">Done</button>}
      </div>
    </div>
  );
}

/** The same said of several is said once. */
function byNote(all: Item[]): Item[][] {
  const notes = [...new Set(all.map((one) => one.note))];
  return notes.map((note) => all.filter((one) => one.note === note));
}
