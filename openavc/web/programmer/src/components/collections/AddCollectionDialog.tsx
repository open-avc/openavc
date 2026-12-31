/**
 * What adding a collection needs a person for: reading a script that came in
 * a file, since adding it runs it, and the questions only a person can answer.
 * An answer can be left for later.
 */
import { useEffect, useState } from "react";
import * as api from "../../api/collectionsClient";
import type { CollectionChoice } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { answeredOver } from "../../store/collectionAnswers";
import { tryToAdd } from "../../store/collectionChanges";
import { editCollection } from "../../store/collectionEdits";
import { addingWindow, useCollectionsStore, type PendingAdd } from "../../store/collectionsStore";
import { InlineError } from "../shared/InlineError";
import { Questions, QuestionsWindow } from "./QuestionsWindow";
import { useChoices } from "./useChoices";
import styles from "./collections.module.css";

export interface AddCollectionDialogProps {
  pending: PendingAdd;
  onClose: () => void;
}

export function AddCollectionDialog(props: AddCollectionDialogProps) {
  const { questions } = props.pending;
  return questions ? <ToAnswer {...props} questions={questions} /> : <ToRead {...props} />;
}

function ToAnswer({ pending, questions: start, onClose }: AddCollectionDialogProps & { questions: CollectionChoice[] }) {
  const { collection, answers: before, choosing, first, failure } = pending;
  const questions = useChoices({
    name: addingWindow(pending), start, all: choosing,
    ask: (answers) => api.collectionQuestions(collection.id, answeredOver(before, answers), first),
  });
  const add = async () => {
    const answers = await questions.ready();
    if (answers) await tryToAdd(pending, answers);
  };
  return (
    <QuestionsWindow title={`Add ${collection.name}`} action="Add" onAction={() => void add()}
      disabled={questions.failure !== null} onClose={onClose}>
      <Questions questions={questions} failure={failure} />
    </QuestionsWindow>
  );
}

function ToRead({ pending, onClose }: AddCollectionDialogProps) {
  const { collection, failure, editing } = pending;
  const isShown = useCollectionsStore((s) => !!s.contents[collection.version]);
  const go = () => void (editing ? editCollection(collection, true) : tryToAdd(pending, {}));
  return (
    <QuestionsWindow title={`${editing ? "Edit" : "Add"} ${collection.name}`} action="Continue" onAction={go}
      disabled={!isShown} onClose={onClose}>
      <Scripts pending={pending} />
      <InlineError message={failure} />
    </QuestionsWindow>
  );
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
        This collection came from a file and has a script in it. A script runs as soon as it is
        {pending.editing ? " opened" : " added"}, so read it first.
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
