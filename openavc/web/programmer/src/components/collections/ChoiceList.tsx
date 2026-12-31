/**
 * What a collection connects to that only a person can say, one picker each:
 * the device it controls, one of its child entities, the page a button goes to,
 * and what another make of device uses instead of a command. Asked when it
 * is added, and in the list of what is not connected yet.
 */
import type { CollectionAnswers, CollectionChoice } from "../../api/collectionsClient";
import { SearchableSelect } from "../shared/SearchableSelect";
import styles from "./collections.module.css";

export interface ChoiceListProps {
  choices: CollectionChoice[];
  /** What has been picked here so far; a choice without one shows the likeliest. */
  answers: CollectionAnswers;
  onAnswer: (key: string, value: string) => void;
}

/** What is picked for a choice: the answer given while it is still there to
 *  pick, else the likeliest. */
export function pickedFor({ key, chosen, options }: CollectionChoice, answers: CollectionAnswers): string {
  const given = answers[key];
  return given === "" || options.some((option) => option.id === given) ? given : chosen;
}

export function ChoiceList({ choices, answers, onAnswer }: ChoiceListProps) {
  return (
    <div className={styles.choices}>
      {choices.map((choice) => {
        const value = pickedFor(choice, answers);
        const note = choice.options.find((option) => option.id === value)?.note || choice.note;
        return (
          <div key={choice.key}>
            <div className={styles.label}>{choice.name}</div>
            {choice.options.length > 0 ? (
              <SearchableSelect
                value={value}
                onChange={(picked) => onAnswer(choice.key, picked)}
                options={optionsOf(choice)}
                placeholder={AS_SAVED.has(choice.kind) ? "Set it later" : "Connect later"}
                testId={`choice-${choice.key}`}
              />
            ) : (
              <div className={styles.muted}>{NOTHING_TO_PICK[choice.kind] ?? "This project has nothing it can connect to."}</div>
            )}
            {note && <div className={styles.muted}>{note}</div>}
          </div>
        );
      })}
    </div>
  );
}

/** What another make of device may have no match for: left alone, it stays as it was saved. */
const AS_SAVED = new Set(["command", "setting", "option", "reading"]);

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
