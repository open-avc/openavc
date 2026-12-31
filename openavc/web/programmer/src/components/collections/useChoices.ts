/**
 * What there is to choose in a window of collection questions, and what has
 * been picked. Naming a device brings up what is used on it, so each pick asks
 * the server again; only the answer to the last one asked counts. The picks
 * are kept while the window is closed, by its name (store/collectionsStore.ts).
 */
import { useEffect, useRef, useState } from "react";
import type { CollectionAnswers, CollectionChoice } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { deviceOf, NO_DRAFT, pickedDevice, pickedOn, type Draft } from "../../store/collectionAnswers";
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
  /** The server is working out what the last pick brings up. */
  asking: boolean;
  pick: (choice: CollectionChoice, value: string) => void;
  /** What every one of them is on. */
  answers: () => CollectionAnswers;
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
  const [asking, setAsking] = useState(false);
  const turn = useRef(0);

  const take = (found: CollectionChoice[]) => {
    setChoices(found);
    setAsked((before) => new Set([...before, ...keysAsked(found)]));
  };
  const askWith = async (now: Draft): Promise<void> => {
    const mine = ++turn.current;
    useCollectionsStore.getState().keepDraft(name, now);
    setAsking(true);
    const [found, problem] = await ask(now.answers).then((some) => [some, null] as const, (e) => [null, parseApiError(e)] as const);
    if (mine !== turn.current) return;
    if (found) take(found);
    setFailure(problem);
    setAsking(false);
  };

  // Another list of them comes when an add is refused, and when the project is read.
  const said = JSON.stringify(start);
  const shown = useRef(isPart ? null : said);
  useEffect(() => {
    const isNew = shown.current !== said;
    const first = turn.current === 0;
    shown.current = said;
    if (Object.keys(draft.answers).length > 0 ? isNew || first : isNew && isPart) void askWith(draft);
    else if (isNew) take(start);
  });

  const isPicked = ({ key, options, typed }: CollectionChoice) => {
    const given = draft.answers[key];
    return given === "" || (given !== undefined && typed !== null) || options.some((option) => option.id === given);
  };
  const valueOf = (choice: CollectionChoice) => (isPicked(choice) ? draft.answers[choice.key] : choice.chosen);
  const pick = (choice: CollectionChoice, value: string) => {
    if (choice.kind === "device") return askWith(pickedDevice(draft, choice, value));
    const on = choices.find((one) => one.kind === "device" && deviceOf(one) === deviceOf(choice));
    return askWith(pickedOn(draft, choice, value, on, on && valueOf(on)));
  };
  const isAsked = (choice: CollectionChoice) =>
    everything || asked.has(choice.key) || choice.key in draft.answers || isOneOfSeveral(choice);
  const others = choices.filter((choice) => choice.kind !== "device" && !isAsked(choice));
  return {
    choices, valueOf, failure, asking,
    isSuggested: (choice) => choice.ask && choice.chosen !== "" && !isPicked(choice),
    // One alone is shown rather than counted.
    isShown: (choice) => isAsked(choice) || (others.length === 1 && choice === others[0]),
    showAll: () => setEverything(true),
    retry: () => void askWith(draft),
    pick: (choice, value) => void pick(choice, value),
    answers: () => Object.fromEntries(choices.filter((choice) => !choice.settled).map((choice) => [choice.key, valueOf(choice)])),
  };
}

const keysAsked = (choices: CollectionChoice[]) => new Set(choices.filter((choice) => choice.ask).map((choice) => choice.key));

const isOneOfSeveral = ({ kind, options }: CollectionChoice) => kind === "device" && options.length > 1;
