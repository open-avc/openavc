/** Connecting what one add brought that is not connected or not set yet: the
 *  same questions as when it is added, for what is left of them, and under them
 *  what else is left, which is put right where it is. */
import { useState } from "react";
import * as api from "../../api/collectionsClient";
import type { AddedCollection } from "../../api/collectionsClient";
import { connectAdded, showPart } from "../../store/collectionChanges";
import { howMuch } from "../../store/collectionLeft";
import { connectingWindow, useCollectionsStore } from "../../store/collectionsStore";
import { Notes } from "./LeftToDo";
import { Questions, QuestionsWindow } from "./QuestionsWindow";
import { useChoices } from "./useChoices";
import styles from "./collections.module.css";

export function ConnectCollectionDialog({ one, onClose }: { one: AddedCollection; onClose: () => void }) {
  const questions = useChoices({
    name: connectingWindow(one.id), start: one.waiting, isPart: true, ask: (answers) => api.addedCollectionQuestions(one.id, answers),
  });
  const [failure, setFailure] = useState<string | null>(null);
  const connect = async () => {
    // One left empty is sent too: it was cleared, where something had been matched for it.
    const answers = await questions.ready();
    if (!answers) return;
    const problem = await connectAdded(one.id, one.name, answers);
    if (problem) setFailure(problem);
    else onClose();
  };
  return (
    <QuestionsWindow
      title={`Connect ${one.name}`} action="Connect" onAction={() => void connect()} onClose={onClose}
      disabled={questions.failure !== null || !Object.values(questions.answers()).some(Boolean)}
    >
      <Questions questions={questions} failure={failure}>
        <Besides one={one} onLeave={onClose} />
      </Questions>
    </QuestionsWindow>
  );
}

/** What is not put right by choosing something here, each to go to. */
function Besides({ one, onLeave }: { one: AddedCollection; onLeave: () => void }) {
  // As it is now: one can be checked off here.
  const { problems, to_check: toCheck } = useCollectionsStore((s) => s.added.find(({ id }) => id === one.id)) ?? one;
  const left = { waiting: [], problems: problems.filter(({ choose }) => !choose), to_check: toCheck };
  if (howMuch(left) === 0) return null;
  return (
    <div className={styles.stack} data-testid="left-besides">
      <div className={styles.heading}>Also left to do</div>
      <Notes one={one} left={left} onShow={(part) => { onLeave(); showPart(part); }} />
    </div>
  );
}
