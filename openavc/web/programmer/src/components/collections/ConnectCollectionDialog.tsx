/** Connecting what one add brought that is not connected yet: the same
 *  questions as when it is added, for what is left of them. */
import { useState } from "react";
import * as api from "../../api/collectionsClient";
import type { AddedCollection } from "../../api/collectionsClient";
import { connectAdded } from "../../store/collectionChanges";
import { connectingWindow } from "../../store/collectionsStore";
import { InlineError } from "../shared/InlineError";
import { ChoiceTable } from "./ChoiceTable";
import { QuestionsWindow } from "./QuestionsWindow";
import { useChoices } from "./useChoices";

export function ConnectCollectionDialog({ one, onClose }: { one: AddedCollection; onClose: () => void }) {
  const questions = useChoices({
    name: connectingWindow(one.id), start: one.waiting, isPart: true, ask: (answers) => api.addedCollectionQuestions(one.id, answers),
  });
  const [failure, setFailure] = useState<string | null>(null);
  const chosen = Object.fromEntries(Object.entries(questions.answers()).filter(([, value]) => value));
  const connect = async () => {
    const problem = await connectAdded(one.id, one.name, chosen);
    if (problem) setFailure(problem);
    else onClose();
  };
  return (
    <QuestionsWindow
      title={`Connect ${one.name}`} action="Connect" onAction={() => void connect()} onClose={onClose}
      disabled={questions.asking || Object.keys(chosen).length === 0}
    >
      <ChoiceTable questions={questions} />
      <InlineError message={failure ?? questions.failure} />
    </QuestionsWindow>
  );
}
