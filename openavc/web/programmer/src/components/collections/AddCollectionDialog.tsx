/**
 * What adding a collection needs a person for: reading a script that came in
 * a file, since adding it runs it, and the questions only a person can answer,
 * each asked once. An answer can be left for later.
 */
import { useEffect, useState } from "react";
import * as api from "../../api/collectionsClient";
import type { CollectionAnswers, CollectionChoice } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { tryToAdd } from "../../store/collectionChanges";
import { useCollectionsStore, type PendingAdd } from "../../store/collectionsStore";
import { InlineError } from "../shared/InlineError";
import { Modal } from "../shared/Modal";
import { ChoiceList, pickedFor } from "./ChoiceList";
import styles from "./collections.module.css";

export function AddCollectionDialog({ pending, onClose }: { pending: PendingAdd; onClose: () => void }) {
  const { collection, questions, failure } = pending;
  const reading = questions === null;
  /** Its scripts are on screen, or there is none to read. */
  const shown = useCollectionsStore((s) => !!s.contents[collection.version]) || !reading;
  const asking = useQuestions(pending);
  const add = () => void tryToAdd(pending, reading ? {} : asking.all());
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
            <ChoiceList choices={asking.choices} answers={asking.answers} onAnswer={asking.answer} />
          </>
        )}
        <InlineError message={failure ?? asking.failure} />
        <div className={styles.actions}>
          <button className={styles.button} onClick={onClose}>Cancel</button>
          <button className={styles.primary} onClick={add} disabled={!shown}>Add</button>
        </div>
      </div>
    </Modal>
  );
}

/** The questions on screen and the answers so far. Naming a device can bring
 *  up the zones it uses, so each answer asks the server again. */
function useQuestions({ collection, questions }: PendingAdd) {
  const [choices, setChoices] = useState<CollectionChoice[]>(questions ?? []);
  const [answers, setAnswers] = useState<CollectionAnswers>({});
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => { if (questions) setChoices(questions); }, [questions]);

  const answer = async (key: string, value: string) => {
    const now = { ...answers, [key]: value };
    setAnswers(now);
    try {
      const found = await api.collectionQuestions(collection.id, now);
      setChoices(found.filter((choice) => choice.ask || choice.key in now));
      setFailure(null);
    } catch (e) {
      setFailure(parseApiError(e));
    }
  };
  /** Every choice on screen with what it shows, answered here or not. */
  const all = (): CollectionAnswers => Object.fromEntries(choices.map((c) => [c.key, pickedFor(c, answers)]));
  return { choices, answers, failure, answer, all };
}

function Scripts({ pending: { collection } }: { pending: PendingAdd }) {
  const contents = useCollectionsStore((s) => s.contents[collection.version]);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    useCollectionsStore.getState().loadContents(collection).catch((e) => setFailure(parseApiError(e)));
  }, [collection]);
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
