/**
 * What is left to do on the selected control, first in its properties: what it
 * does or shows on a device that nobody has said yet, chosen here, and what
 * else a person is not done with. The canvas marks the same controls.
 */
import { useState } from "react";
import * as api from "../../api/collectionsClient";
import type { AddedCollection, CollectionChoice } from "../../api/collectionsClient";
import { deviceOf } from "../../store/collectionAnswers";
import { connectAdded, showPart } from "../../store/collectionChanges";
import { howMuch, isToChoose, leftOn, type Left } from "../../store/collectionLeft";
import { connectingWindow, useCollectionsStore } from "../../store/collectionsStore";
import { InlineError } from "../shared/InlineError";
import { Section } from "../ui-builder/Section";
import { ChoicePicker } from "./ChoicePicker";
import { Notes, ToConnect } from "./LeftToDo";
import { useChoices, type Choices } from "./useChoices";
import styles from "./collections.module.css";

export function LeftOnControl({ control }: { control: string }) {
  const added = useCollectionsStore((s) => s.added);
  const one = added.find((each) => howMuch(leftOn(each, control)) > 0);
  if (!one) return null;
  const left = leftOn(one, control);
  return (
    <Section title="Left to do" icon={<span className={styles.mark}>!</span>}>
      <div className={styles.stack} data-testid="left-on-control">
        {/* Once some of it is chosen, what is left is asked afresh. */}
        <ToChoose key={JSON.stringify([one.id, control, left])} one={one} control={control} left={left} />
        <Notes one={one} left={{ ...left, problems: left.problems.filter((problem) => !problem.choose) }} onShow={showPart} here={control} />
        <ForAll one={one} left={left} />
      </div>
    </Section>
  );
}

/** What there is to choose. A device is chosen for everything that uses it, in
 *  the window; the rest is chosen here. */
function ToChoose({ one, control, left }: { one: AddedCollection; control: string; left: Left }) {
  if (!isToChoose(left)) return null;
  if (left.waiting.some((choice) => choice.kind === "device")) return <ToConnect one={one} waiting={left.waiting} />;
  return <ChooseHere one={one} control={control} />;
}

/** The way to choose for the other controls at the same time. */
function ForAll({ one, left }: { one: AddedCollection; left: Left }) {
  if (!one.can_connect || howMuch(left) === howMuch(one)) return null;
  return (
    <button className={styles.link} onClick={() => useCollectionsStore.getState().startConnecting(one)}>
      Everything left in {one.name}…
    </button>
  );
}

function ChooseHere({ one, control }: { one: AddedCollection; control: string }) {
  const questions = useChoices({
    name: connectingWindow(one.id), start: [], isPart: true, ask: (answers) => api.addedCollectionQuestions(one.id, answers, control),
  });
  const [failure, setFailure] = useState<string | null>(null);
  const connect = async () => {
    const answers = await questions.ready();
    if (answers) setFailure(await connectAdded(one.id, one.name, answers));
  };
  const devices = questions.choices.filter((choice) => choice.kind === "device");
  const isOnNone = (choice: CollectionChoice) => !deviceOf(choice);
  return (
    <>
      {devices.map((device) => (
        <Fields key={device.key} questions={questions} on={device.options[0]?.name}
          choices={questions.choices.filter((choice) => choice !== device && deviceOf(choice) === deviceOf(device))} />
      ))}
      <Fields questions={questions} choices={questions.choices.filter(isOnNone)} />
      <InlineError message={failure ?? questions.failure} />
      <div>
        <button className={styles.primary} onClick={() => void connect()} disabled={questions.failure !== null || !Object.values(questions.answers()).some(Boolean)}>
          Connect
        </button>
      </div>
    </>
  );
}

/** Each thing to choose over its picker, under the device they are `on`. */
function Fields({ choices, on, questions }: { choices: CollectionChoice[]; on?: string; questions: Choices }) {
  const shown = choices.filter(questions.isShown);
  if (shown.length === 0) return null;
  return (
    <div className={styles.fields}>
      {on && <div className={styles.name}>On {on}</div>}
      {shown.map((choice) => {
        const note = choice.options.find((option) => option.id === questions.valueOf(choice))?.note || choice.note;
        return (
          <div key={choice.key}>
            <div className={styles.label}>{choice.name}</div>
            <ChoicePicker choice={choice} questions={questions} />
            {note && <div className={styles.muted}>{note}</div>}
          </div>
        );
      })}
    </div>
  );
}
