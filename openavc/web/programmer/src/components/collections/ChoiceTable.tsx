/**
 * What a collection connects to, the collection's side on the left and this
 * project's on the right: each device it uses with a picker for the one here,
 * and under it a line for each thing that is used on it: the control it is
 * for, what that did, and a picker for what it does here. Pages, device groups
 * and controls it needs from the project come last.
 */
import type { ReactNode } from "react";
import type { CollectionChoice } from "../../api/collectionsClient";
import { deviceOf, isInstead } from "../../store/collectionAnswers";
import { ChoicePicker, idIfShared } from "./ChoicePicker";
import type { Choices } from "./useChoices";
import styles from "./collections.module.css";

/** `steady` keeps it one height, however many lines an answer brings up. `children` come last in it. */
export function ChoiceTable({ questions, steady = false, children }: { questions: Choices; steady?: boolean; children?: ReactNode }) {
  const { choices, isShown } = questions;
  const devices = choices.filter((choice) => choice.kind === "device");
  const others = choices.filter((choice) => !deviceOf(choice) && isShown(choice));
  return (
    <div className={`${styles.questions} ${steady ? styles.steady : ""}`}>
      {(devices.some((device) => !device.settled) || others.length > 0) && (
        <div className={styles.device}>
          <div className={styles.heading}>In the collection</div>
          <div className={styles.heading}>In this project</div>
        </div>
      )}
      {devices.map((device) => <OneDevice key={device.key} device={device} questions={questions} />)}
      {others.length > 0 && <Rows choices={others} questions={questions} />}
      <EmptyOnes questions={questions} />
      <TheRest questions={questions} />
      {children}
    </div>
  );
}

/** What becomes of one that is left without an answer. */
function EmptyOnes({ questions: { choices, isShown, valueOf } }: { questions: Choices }) {
  const isEmpty = (choice: CollectionChoice) => isShown(choice) && !valueOf(choice);
  if (!choices.filter(isInstead).some(isEmpty)) return null;
  return (
    <div className={styles.muted}>
      Anything left empty can be chosen later. Its control is marked on the page, and pressing it only says that it is not set up yet.
    </div>
  );
}

/** What is not put in front of the person, there to be looked at. */
function TheRest({ questions: { choices, isShown, showAll } }: { questions: Choices }) {
  const hidden = choices.filter((choice) => choice.kind !== "device" && !isShown(choice));
  if (hidden.length === 0) return null;
  return <button className={styles.link} onClick={showAll}>Show {hidden.length} more, already matched</button>;
}

function OneDevice({ device, questions }: { device: CollectionChoice; questions: Choices }) {
  const its = questions.choices.filter((choice) => choice !== device && deviceOf(choice) === deviceOf(device)).filter(questions.isShown);
  const isAlone = its.length === 0;
  if (isAlone && !questions.isShown(device)) return null;
  const here = optionOf(device, questions);
  return (
    <section className={styles.stack} aria-label={device.name}>
      {device.settled ? <Connected name={here?.name} make={here?.note} /> : <WhichDevice device={device} questions={questions} />}
      {!isAlone && <Rows choices={its} questions={questions} />}
    </section>
  );
}

/** A device that is connected, over what is left to choose on it. */
function Connected({ name, make }: { name?: string; make?: string }) {
  return (
    <div>
      <span className={styles.name}>{name}</span> <span className={styles.muted}>{make}</span>
    </div>
  );
}

/** The device it was saved with, and the one to use for it. */
function WhichDevice({ device, questions }: { device: CollectionChoice; questions: Choices }) {
  return (
    <div className={styles.device}>
      <div className={styles.name}>{device.name}</div>
      <div>
        <ChoicePicker choice={device} questions={questions} />
        <AboutChosen choice={device} questions={questions} />
      </div>
    </div>
  );
}

/** What tells the picked one from the others: its id where another has the same name, and what is said of it. */
function AboutChosen({ choice, questions }: { choice: CollectionChoice; questions: Choices }) {
  const picked = optionOf(choice, questions);
  const id = picked && idIfShared(choice.options, picked);
  return <Note>{[id, picked?.note || choice.note].filter(Boolean).join(" · ")}</Note>;
}

/** The option a choice is on. */
const optionOf = (choice: CollectionChoice, { valueOf }: Choices) => choice.options.find((option) => option.id === valueOf(choice));

/** One line each. */
function Rows({ choices, questions }: { choices: CollectionChoice[]; questions: Choices }) {
  return (
    <table className={styles.table}>
      <tbody>
        {choices.map((choice) => (
          <tr key={choice.key}>
            <td><What choice={choice} /></td>
            <td>
              <ChoicePicker choice={choice} questions={questions} />
              <AboutChosen choice={choice} questions={questions} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** What a line is about: the controls it is for with what they did under it,
 *  or a thing on the device with what uses it under that. */
function What({ choice }: { choice: CollectionChoice }) {
  const by = <span title={choice.used_by.join(", ")}>{fewOf(choice.used_by)}</span>;
  const isFor = isInstead(choice) && choice.used_by.length > 0;
  const [first, second] = isFor ? [by, choice.name] : [choice.name, by];
  return (
    <>
      <div className={styles.name}>{first}</div>
      <div className={styles.muted}>{second}</div>
    </>
  );
}

/** The most names said of what uses something. */
const NAMES = 3;

function fewOf(names: string[]): string {
  const more = names.length - NAMES;
  return names.slice(0, more === 1 ? NAMES + 1 : NAMES).join(", ") + (more > 1 ? ` and ${more} more` : "");
}

function Note({ children }: { children: ReactNode }) {
  return children ? <div className={styles.muted}>{children}</div> : null;
}
