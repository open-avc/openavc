/**
 * What adding a collection needs a person for: reading a script that came in
 * a file, since adding it runs it, and the questions only a person can answer.
 * An answer can be left for later.
 */
import { useEffect, useState } from "react";
import * as api from "../../api/collectionsClient";
import type { CollectionChoice } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { tryToAdd } from "../../store/collectionChanges";
import { answeredOver, useCollectionsStore, type PendingAdd } from "../../store/collectionsStore";
import { InlineError } from "../shared/InlineError";
import { Modal } from "../shared/Modal";
import { ChoiceList } from "./ChoiceList";
import { useChoices } from "./useChoices";
import styles from "./collections.module.css";

export function AddCollectionDialog({ pending, onClose }: { pending: PendingAdd; onClose: () => void }) {
  const { collection, questions, failure } = pending;
  const reading = questions === null;
  /** Its scripts are on screen, or there is none to read. */
  const shown = useCollectionsStore((s) => !!s.contents[collection.version]) || !reading;
  const { choices, answers, answer, asking, take, failure: notAsked } = useQuestions(pending);
  const add = () => void tryToAdd(pending, reading ? {} : take());
  return (
    <Modal onClose={onClose} label={`Add ${collection.name}`} closeOnBackdrop={false}
      panelStyle={{ width: reading ? "min(760px, 92vw)" : "min(460px, 92vw)", padding: "var(--space-xl)" }}>
      <div className={styles.window}>
        <h3 style={{ fontSize: "var(--font-size-lg)" }}>Add {collection.name}</h3>
        {reading ? (
          <Scripts pending={pending} />
        ) : (
          <>
            <div className={styles.muted}>Choose what it works with in this project.</div>
            <div className={styles.questions}>
              <ChoiceList choices={choices} answers={answers} onAnswer={answer} />
            </div>
          </>
        )}
        <InlineError message={failure ?? notAsked} />
        <div className={styles.actions}>
          <button className={styles.button} onClick={onClose}>Cancel</button>
          <button className={styles.primary} onClick={add} disabled={!shown || asking}>Add</button>
        </div>
      </div>
    </Modal>
  );
}

const NONE: CollectionChoice[] = [];

/** The questions to put on screen: those only a person can answer, and any
 *  that is there already, so none goes from under them. */
function useQuestions({ collection, questions, answers: before }: PendingAdd) {
  return useChoices(questions ?? NONE, async (answers, onScreen) => {
    const found = await api.collectionQuestions(collection.id, answeredOver(before, answers));
    return found.filter((choice) => choice.ask || onScreen.has(choice.key));
  });
}

function Scripts({ pending }: { pending: PendingAdd }) {
  const { collection } = pending;
  const contents = useCollectionsStore((s) => s.contents[collection.version]);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    useCollectionsStore.getState().loadContents(collection).then(
      // Replaced since the list was read: the scripts it has now are the ones to read.
      (now) => { if (live && now.version !== collection.version) useCollectionsStore.setState({ adding: { ...pending, collection: now } }); },
      (e) => { if (live) setFailure(parseApiError(e)); },
    );
    return () => { live = false; };
  }, [collection, pending]);
  return (
    <>
      <div>
        This collection came from a file and has a script in it. A script runs as soon as it is added, so read it first.
      </div>
      <InlineError message={failure} />
      <div className={styles.scroll}>
        {Object.entries(contents?.scripts ?? {}).map(([id, source]) => (
          <div key={id}>
            <div className={styles.label}>{id}.py</div>
            {contents.runs[id].length > 0 && (
              <ul className={styles.lines}>{contents.runs[id].map((line) => <li key={line}>{line}</li>)}</ul>
            )}
            <pre className={styles.code}>{source}</pre>
          </div>
        ))}
      </div>
    </>
  );
}
