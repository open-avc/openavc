/**
 * What a person picks in a window of collection questions, and what happens to
 * the rest of it when one of them is picked again.
 */
import type { CollectionAnswers, CollectionChoice } from "../api/collectionsClient";

/** What has been picked in one window, kept while it is closed. */
export interface Draft {
  answers: CollectionAnswers;
  /** What was picked on each device, to bring back when it is picked again:
   *  its child entities by the device itself, and the rest by what is said of
   *  it (its make), so that a second device of that make has them too. */
  byDevice: Record<string, CollectionAnswers>;
  byMake: Record<string, CollectionAnswers>;
}

export const NO_DRAFT: Draft = { answers: {}, byDevice: {}, byMake: {} };

/** The kinds of choice that belong to a device. */
const ON_A_DEVICE = ["do", "setting", "with", "reading", "value", "child"];

/** The device a choice is about, by the collection's own name for it; "" for any other. */
export function deviceOf({ kind, key }: Pick<CollectionChoice, "kind" | "key">): string {
  return kind === "device" || ON_A_DEVICE.includes(kind) ? key.split(":")[1] : "";
}

/** What another make of device may have nothing for: left alone, it does nothing until it is set. */
export const isInstead = ({ kind }: Pick<CollectionChoice, "kind">) => ON_A_DEVICE.includes(kind) && kind !== "child";

/** The answers left once a choice is picked again: those that belonged to a device go with it. */
function withoutItsOwn(answers: CollectionAnswers, key: string): CollectionAnswers {
  const [kind, device] = key.split(":");
  if (kind !== "device") return answers;
  const isOwn = (other: string) => ON_A_DEVICE.some((one) => other.startsWith(`${one}:${device}:`));
  return Object.fromEntries(Object.entries(answers).filter(([other]) => !isOwn(other)));
}

/** Answers with later ones over them. What was picked from a device goes with it. */
export function answeredOver(before: CollectionAnswers, now: CollectionAnswers): CollectionAnswers {
  return { ...Object.keys(now).filter((key) => now[key] !== before[key]).reduce(withoutItsOwn, before), ...now };
}

/** Where what is picked on a device is remembered. Its make goes with the
 *  device, which can be on another driver the next time. */
function placesOf(device: CollectionChoice, id: string) {
  const make = `${device.key}=${device.options.find((option) => option.id === id)?.note ?? ""}`;
  return { own: `${make} ${id}`, make };
}

/** Pick a device. What was picked on it before, or on another of its make, comes back. */
export function pickedDevice(draft: Draft, device: CollectionChoice, id: string): Draft {
  const { own, make } = placesOf(device, id);
  const answers = { ...withoutItsOwn(draft.answers, device.key), ...draft.byMake[make], ...draft.byDevice[own], [device.key]: id };
  return { ...draft, answers };
}

/** Pick anything else, which is on `device` with the id `id` when it is on one. */
export function pickedOn(draft: Draft, choice: CollectionChoice, value: string, device?: CollectionChoice, id = ""): Draft {
  const answers = { ...draft.answers, [choice.key]: value };
  if (!device || !id) return { ...draft, answers };
  const { own, make } = placesOf(device, id);
  const kept = (held: Record<string, CollectionAnswers>, place: string) => ({ ...held, [place]: { ...held[place], [choice.key]: value } });
  return choice.kind === "child"
    ? { ...draft, answers, byDevice: kept(draft.byDevice, own) }
    : { ...draft, answers, byMake: kept(draft.byMake, make) };
}

/** What is kept once it is added: how each make was answered, for the next one. */
export const forTheNext = ({ byMake }: Draft): Draft => ({ ...NO_DRAFT, byMake });

/** Without the child entities that are other ones now: what was "Zone 01" is
 *  "Output 01" once another command is picked for it. */
export function stillMeant(draft: Draft, before: CollectionChoice[], now: CollectionChoice[]): Draft {
  const called = (choices: CollectionChoice[], key: string) =>
    choices.find((choice) => choice.key === key)?.options.find((option) => option.id === draft.answers[key])?.name;
  const isOther = (key: string) => {
    const [was, is] = [called(before, key), called(now, key)];
    return was !== undefined && is !== undefined && was !== is;
  };
  const gone = now.filter((choice) => choice.kind === "child" && isOther(choice.key)).map((choice) => choice.key);
  if (gone.length === 0) return draft;
  const without = (answers: CollectionAnswers) => Object.fromEntries(Object.entries(answers).filter(([key]) => !gone.includes(key)));
  const byDevice = Object.fromEntries(Object.entries(draft.byDevice).map(([place, answers]) => [place, without(answers)]));
  return { ...draft, answers: without(draft.answers), byDevice };
}
