/** What one thing in a collection is here: picked from a list with the
 *  likeliest first, or written in where there is nothing to pick from. */
import { useState } from "react";
import type { CollectionChoice, TypedValue } from "../../api/collectionsClient";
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
        placeholder={LATER}
        testId={`choice-${choice.key}`}
      />
      {questions.isSuggested(choice) && <span className={styles.tag} title={SUGGESTED}>Suggested</span>}
    </div>
  );
}

const LATER = "Choose later";
const SUGGESTED = "The closest match. Choose another one if it is not right.";

/** A value to write in, taken once it is finished. */
function Written({ choice, typed, value, onPick }: {
  choice: CollectionChoice; typed: TypedValue; value: string; onPick: (value: string) => void;
}) {
  const held = shownOf(typed, value);
  const [text, setText] = useState(held);
  const range = rangeOf(typed);
  const isWrong = text !== "" && !takes(typed, text);
  const finish = () => {
    if (text !== held && !isWrong) onPick(text && typed.before + text);
  };
  return (
    <>
      <input
        className={styles.input}
        type={typed.is_number ? "number" : "text"}
        {...limitsOf(typed)}
        value={text}
        placeholder={LATER}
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

const limitsOf = ({ low, high, is_id: isId }: TypedValue) => ({ min: low ?? undefined, max: high ?? undefined, step: isId ? 1 : "any" });

/** An answer as it is written: an id without its type, and without the zeros before a number. */
function shownOf({ before, is_id: isId, is_number: isNumber }: TypedValue, answer: string): string {
  const written = answer.startsWith(before) ? answer.slice(before.length) : answer;
  return written && isId && isNumber ? String(Number(written)) : written;
}

function takes({ is_number: isNumber, is_id: isId, low, high }: TypedValue, text: string): boolean {
  if (!isNumber) return !isId || AN_ID.test(text);
  const value = Number(text);
  return Number.isFinite(value) && (!isId || Number.isInteger(value)) && value >= (low ?? -Infinity) && value <= (high ?? Infinity);
}

/** What the id of a child entity can be (`core/collection_choice.py`). */
const AN_ID = /^[A-Za-z0-9_-]+$/;

function rangeOf({ low, high }: TypedValue): string {
  if (low !== null && high !== null) return `${low} to ${high}`;
  if (low !== null) return `${low} or more`;
  return high !== null ? `${high} or less` : "";
}

/** Its options by name, with the id beside two that share one. */
function optionsOf({ options }: CollectionChoice) {
  return options.map((option) => ({
    value: option.id,
    label: option.name || option.id,
    meta: idIfShared(options, option),
    note: option.note || undefined,
  }));
}

/** The id of an option whose name another one has too. */
export function idIfShared(options: CollectionChoice["options"], { id, name }: { id: string; name: string }): string | undefined {
  return options.some((other) => other.id !== id && other.name === name) ? id : undefined;
}

/** What to do when the project has nothing a choice could be. */
const NOTHING_TO_PICK: Record<string, string> = {
  device: "No device in this project works with this. Add one in Devices, then connect it here.",
  child: "The device has not reported any yet. Connect it once the device is online.",
  group: "This project has no device groups. Add one in Devices, then connect it here.",
  page: "This project has no other page to go to.",
};
