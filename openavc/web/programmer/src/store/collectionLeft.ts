/** What is left to do in what was added to the project: how much, what of it is
 *  put right by choosing, and what is on one control. */
import type { AddedCollection, AddedParts } from "../api/collectionsClient";

export type Left = Pick<AddedParts, "waiting" | "problems" | "to_check">;

const every = ({ waiting, problems, to_check: toCheck }: Left) => [...waiting, ...problems, ...toCheck];

export const howMuch = (left: Left): number => every(left).length;

/** "1 thing", "3 things". */
export const things = (count: number) => `${count} ${count === 1 ? "thing" : "things"}`;

/** Whether some of it is put right by choosing. */
export const isToChoose = ({ waiting, problems }: Left) => waiting.length > 0 || problems.some((one) => one.choose);

/** What of it is on one control, by way of a macro or a script it runs too. */
export function leftOn({ waiting, problems, to_check: toCheck }: Left, control: string): Left {
  const isOn = (one: { controls: string[] }) => one.controls.includes(control);
  return { waiting: waiting.filter(isOn), problems: problems.filter(isOn), to_check: toCheck.filter(isOn) };
}

/** The first control that something is left to do on. */
export const firstControl = (left: Left): string | undefined => every(left).flatMap((one) => one.controls)[0];

/** What is left to do on each control, in words. */
export function leftInWords(added: AddedCollection[]): Map<string, string> {
  const words = new Map<string, string[]>();
  const say = (controls: string[], line: string) => {
    for (const control of controls) words.set(control, [...(words.get(control) ?? ["Left to do:"]), line]);
  };
  for (const { waiting, problems, to_check: toCheck } of added) {
    for (const one of waiting) say(one.controls, `Choose what ${one.name} is here.`);
    for (const one of [...problems, ...toCheck]) say(one.controls, one.note);
  }
  return new Map([...words].map(([control, lines]) => [control, [...new Set(lines)].join("\n")]));
}
