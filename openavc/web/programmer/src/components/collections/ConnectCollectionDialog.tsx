/** Connecting what one add brought that is not connected or not set yet: the
 *  same questions as when it is added, for what is left of them. */
import { useState } from "react";
import * as api from "../../api/collectionsClient";
import type { AddedCollection } from "../../api/collectionsClient";
import { connectAdded } from "../../store/collectionChanges";
import { connectingWindow } from "../../store/collectionsStore";
import { isBehind, Questions, QuestionsWindow } from "./QuestionsWindow";
import { useChoices } from "./useChoices";

export function ConnectCollectionDialog({ one, onClose }: { one: AddedCollection; onClose: () => void }) {
  const questions = useChoices({
    name: connectingWindow(one.id), start: one.waiting, isPart: true, ask: (answers) => api.addedCollectionQuestions(one.id, answers),
  });
  const [failure, setFailure] = useState<string | null>(null);
  // One left empty is sent too: it was cleared, where something had been matched for it.
  const answers = questions.answers();
  const connect = async () => {
    const problem = await connectAdded(one.id, one.name, answers);
    if (problem) setFailure(problem);
    else onClose();
  };
  return (
    <QuestionsWindow
      title={`Connect ${one.name}`} action="Connect" onAction={() => void connect()} onClose={onClose}
      disabled={isBehind(questions) || !Object.values(answers).some(Boolean)}
    >
      <Questions questions={questions} failure={failure} />
    </QuestionsWindow>
  );
}
