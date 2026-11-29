/** A select's options for one of the Builder's choice lists
 *  (contractChoices.ts, or valueTypeTraits.ts's), each value under its
 *  label, in the list's order. */

import type { Choice } from "./contractChoices";

export function ChoiceOptions<T extends string | number>({
  choices,
}: {
  choices: readonly Choice<T>[];
}) {
  return (
    <>
      {choices.map((choice) => (
        <option key={choice.value} value={choice.value}>
          {choice.label}
        </option>
      ))}
    </>
  );
}
