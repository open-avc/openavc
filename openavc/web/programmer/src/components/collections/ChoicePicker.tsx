/** What one thing in a collection is here: picked from a list with the
 *  likeliest first, or written in where there is nothing to pick from. */
import { useState } from "react";
import type { CollectionChoice, TypedValue } from "../../api/collectionsClient";
import { isInstead } from "../../store/collectionAnswers";
import { SearchableSelect } from "../shared/SearchableSelect";
import type { Choices } from "./useChoices";
import styles from "./collections.module.css";

export function ChoicePicker({ choice, questions }: { choice: CollectionChoice; questions: Choices }) {
  const value = questions.valueOf(choice);
  const pick = (picked: string) => questions.pick(choice, picked);
  if (choice.typed) return <Written key={value} choice={choice} typed={choice.typed} value={value} onPick={pick} />;
  if (choice.options.length === 0) {
    return <div className={styles.muted}>{NOTHING_TO_PICK[choice.kind] ?? "This project has nothing it can connect to."}</div>;
  }
  return (
    <div className={styles.picker}>
      <SearchableSelect
        value={value}
        onChange={pick}
        options={optionsOf(choice)}
        placeholder={isInstead(choice) ? "Set it later" : "Connect later"}
        testId={`choice-${choice.key}`}
      />
      {questions.isSuggested(choice) && <span className={styles.tag} title={SUGGESTED}>Suggested</span>}
    </div>
  );
}

const SUGGESTED = "The closest match. Choose another one if it is not right.";

/** A value to write in, taken once it is finished. */
function Written({ choice, typed, value, onPick }: {
  choice: CollectionChoice; typed: TypedValue; value: string; onPick: (value: string) => void;
}) {
  const [text, setText] = useState(value);
  const range = rangeOf(typed);
  const isWrong = text !== "" && !takes(typed, text);
  const finish = () => {
    if (text !== value && !isWrong) onPick(text);
  };
  return (
    <>
      <input
        className={styles.input}
        type={typed.is_number ? "number" : "text"}
        min={typed.low ?? undefined}
        max={typed.high ?? undefined}
        step="any"
        value={text}
        placeholder="Set it later"
        aria-label={choice.name}
        aria-invalid={isWrong}
        data-testid={`choice-${choice.key}`}
        onChange={(e) => setText(e.target.value)}
        onBlur={finish}
        onKeyDown={(e) => { if (e.key === "Enter") finish(); }}
      />
      {range && <div className={isWrong ? styles.wrong : styles.muted}>{range}</div>}
    </>
  );
}

function takes({ is_number: isNumber, low, high }: TypedValue, text: string): boolean {
  const value = Number(text);
  return !isNumber || (Number.isFinite(value) && value >= (low ?? -Infinity) && value <= (high ?? Infinity));
}

function rangeOf({ low, high }: TypedValue): string {
  if (low !== null && high !== null) return `${low} to ${high}`;
  if (low !== null) return `${low} or more`;
  return high !== null ? `${high} or less` : "";
}

/** Its options by name, with the id beside two that share one. */
function optionsOf({ options }: CollectionChoice) {
  const names = options.map((option) => option.name);
  return options.map(({ id, name, note }) => ({
    value: id,
    label: name || id,
    meta: names.filter((other) => other === name).length > 1 ? id : undefined,
    hint: note || undefined,
  }));
}

/** What to do when the project has nothing a choice could be. */
const NOTHING_TO_PICK: Record<string, string> = {
  device: "No device in this project works with this. Add one in Devices, then connect it here.",
  child: "The device has not reported any yet. Connect it once the device is online.",
  group: "This project has no device groups. Add one in Devices, then connect it here.",
  page: "This project has no other page to go to.",
};
