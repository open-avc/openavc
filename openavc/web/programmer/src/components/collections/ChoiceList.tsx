/**
 * What a collection connects to that only a person can say, one picker each:
 * the device it controls, the zone, the page a button goes to. Asked when it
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

/** What is picked for a choice: the answer given, else the likeliest. */
export function pickedFor(choice: CollectionChoice, answers: CollectionAnswers): string {
  return answers[choice.key] ?? choice.chosen;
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
                options={choice.options.map(({ id, name, note: about }) => ({
                  value: id, label: name || id, meta: name && name !== id ? id : undefined, hint: about || undefined,
                }))}
                placeholder="Connect later"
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

/** What to do when the project has nothing a choice could be. */
const NOTHING_TO_PICK: Record<string, string> = {
  device: "No device in this project works with this. Add one in Devices, then connect it here.",
  child: "The device has not reported any yet. Connect it once the device is online.",
  group: "This project has no device groups. Add one in Devices, then connect it here.",
  page: "This project has no other page to go to.",
};
