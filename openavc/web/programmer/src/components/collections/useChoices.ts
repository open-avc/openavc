/**
 * What there is to choose in a window of collection questions, and what has
 * been picked. Naming a device brings up what is used on it, so each pick asks
 * the server again; only the answer to the last one asked counts, and what is
 * done with them waits for it. The picks
 * are kept while the window is closed, by its name (store/collectionsStore.ts).
 */
import { useEffect, useRef, useState } from "react";
import type { CollectionAnswers, CollectionChoice } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { deviceOf, isInstead, NO_DRAFT, pickedDevice, pickedOn, remembered, type Draft } from "../../store/collectionAnswers";
import { useCollectionsStore } from "../../store/collectionsStore";

export interface Choices {
  /** Everything there is to choose. */
  choices: CollectionChoice[];
  /** Whether one is put in front of the person: it is asked, it was picked
   *  here, or there is another device to pick. */
  isShown: (choice: CollectionChoice) => boolean;
  /** Show the others too, matched without asking. */
  showAll: () => void;
  /** What a choice is on: what was picked here, else the likeliest. */
  valueOf: (choice: CollectionChoice) => string;
  /** Whether that is only the likeliest, which nobody has picked. */
  isSuggested: (choice: CollectionChoice) => boolean;
  /** Why the last pick could not be worked out: what is shown is from before it. */
  failure: string | null;
  /** Ask that again. */
  retry: () => void;
  pick: (choice: CollectionChoice, value: string) => void;
  /** What every one of them is on. */
  answers: () => CollectionAnswers;
  /** The same, once the server has worked out the last pick: null when that
   *  brought up something else to choose, or could not be done. */
  ready: () => Promise<CollectionAnswers | null>;
}

export interface Window {
  name: string;
  /** What there is to choose to begin with. */
  start: CollectionChoice[];
  /** `start` is not all of it. */
  isPart?: boolean;
  /** Everything is put in front of the person. */
  all?: boolean;
  ask: (answers: CollectionAnswers) => Promise<CollectionChoice[]>;
}

export function useChoices({ name, start, isPart = false, all = false, ask }: Window): Choices {
  const draft = useCollectionsStore((s) => s.drafts[name] ?? NO_DRAFT);
  const [choices, setChoices] = useState(start);
  const [everything, setEverything] = useState(all);
  const [asked, setAsked] = useState(() => keysAsked(start));
  const [failure, setFailure] = useState<string | null>(null);
  const turn = useRef(0);
  const underWay = useRef<Promise<CollectionChoice[] | null> | null>(null);

  const take = (found: CollectionChoice[]) => {
    setChoices(found);
    setAsked((before) => new Set([...before, ...keysAsked(found)]));
  };
  const askFor = async (now: Draft): Promise<CollectionChoice[] | null> => {
    const mine = ++turn.current;
    const [found, problem] = await ask(now.answers).then((some) => [some, null] as const, (e) => [null, parseApiError(e)] as const);
    if (mine !== turn.current) return underWay.current;
    underWay.current = null;
    if (found) take(found);
    setFailure(problem);
    return found;
  };
  const askWith = (now: Draft) => {
    useCollectionsStore.getState().keepDraft(name, now);
    underWay.current = askFor(now);
  };

  // Another list of them comes when an add is refused, and when the project is read.
  const said = JSON.stringify(start);
  const shown = useRef(isPart ? null : said);
  useEffect(() => {
    const isNew = shown.current !== said;
    const first = turn.current === 0;
    shown.current = said;
    const now = first ? remembered(draft, start) : draft;
    if (Object.keys(now.answers).length > 0 ? isNew || first : isNew && isPart) askWith(now);
    else if (isNew) take(start);
  });

  const isPicked = (choice: CollectionChoice) => isAnswer(choice, draft.answers[choice.key]);
  const valueOf = (choice: CollectionChoice) => valueIn(choice, draft.answers);
  const pick = (choice: CollectionChoice, value: string) => {
    if (choice.kind === "device") return askWith(pickedDevice(draft, choice, value));
    const on = choices.find((one) => one.kind === "device" && deviceOf(one) === deviceOf(choice));
    return askWith(pickedOn(draft, choice, value, on, on && valueOf(on)));
  };
  const isAsked = (choice: CollectionChoice) =>
    everything || asked.has(choice.key) || choice.key in draft.answers || isOneOfSeveral(choice);
  const ready = async () => {
    if (!underWay.current) return failure ? null : answersOf(choices, draft.answers);
    const found = await underWay.current;
    if (!found || [...keysAsked(found)].some((key) => !asked.has(key))) return null;
    return answersOf(found, draft.answers);
  };
  return {
    choices, valueOf, failure, pick, ready,
    isSuggested: (choice) => choice.ask && choice.chosen !== "" && !isPicked(choice),
    isShown: isAsked,
    showAll: () => setEverything(true),
    retry: () => askWith(draft),
    answers: () => answersOf(choices, draft.answers),
  };
}

/** Whether a choice can be on what was given for it. */
function isAnswer({ options, typed }: CollectionChoice, given: string | undefined): given is string {
  return given === "" || (given !== undefined && typed !== null) || options.some((option) => option.id === given);
}

function valueIn(choice: CollectionChoice, answers: CollectionAnswers): string {
  const given = answers[choice.key];
  return isAnswer(choice, given) ? given : choice.chosen;
}

const answersOf = (choices: CollectionChoice[], answers: CollectionAnswers): CollectionAnswers =>
  Object.fromEntries(choices.filter((choice) => !choice.settled).map((choice) => [choice.key, valueIn(choice, answers)]));

/** Those a person has to see: asked, to be looked at, without an answer or
 *  anything to pick from, or a child entity of another make of device, which
 *  nothing but its name says is the one. */
const keysAsked = (choices: CollectionChoice[]) =>
  new Set(choices.filter((choice) => choice.ask || choice.unsure || isWithout(choice) || isElsewhere(choice, choices)).map((choice) => choice.key));

const isWithout = ({ options, typed, settled, chosen }: CollectionChoice) => !settled && (!chosen || (options.length === 0 && !typed));

const isElsewhere = (choice: CollectionChoice, choices: CollectionChoice[]) =>
  choice.kind === "child" && choices.some((other) => isInstead(other) && deviceOf(other) === deviceOf(choice));

const isOneOfSeveral = ({ kind, options }: CollectionChoice) => kind === "device" && options.length > 1;
