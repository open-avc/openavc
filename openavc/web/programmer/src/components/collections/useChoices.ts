/**
 * The pickers of what a collection connects to, and what has been picked in
 * them. Naming a device brings up the zones it uses, so each pick asks the
 * server again; only the answer to the last one asked counts.
 */
import { useEffect, useRef, useState } from "react";
import type { CollectionAnswers, CollectionChoice } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { pickedFor } from "./ChoiceList";

export interface Choices {
  choices: CollectionChoice[];
  /** What has been picked here so far. */
  answers: CollectionAnswers;
  failure: string | null;
  /** The server is working out what the last pick brings up. */
  asking: boolean;
  answer: (key: string, value: string) => void;
  /** What every picker shows, picked here or not, kept as picked from now on. */
  take: () => CollectionAnswers;
}

/** `start` is what there is to choose to begin with. Another list of them,
 *  once something has been picked, asks for the pickers that go with the
 *  picks. */
export function useChoices(
  start: CollectionChoice[],
  ask: (answers: CollectionAnswers, onScreen: Set<string>) => Promise<CollectionChoice[]>,
): Choices {
  const [choices, setChoices] = useState(start);
  const [answers, setAnswers] = useState<CollectionAnswers>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const turn = useRef(0);

  const askWith = async (now: CollectionAnswers) => {
    const mine = ++turn.current;
    setAnswers(now);
    setAsking(true);
    const onScreen = new Set(choices.map((choice) => choice.key));
    const [found, problem] = await ask(now, onScreen).then((all) => [all, null] as const, (e) => [null, parseApiError(e)] as const);
    if (mine !== turn.current) return;
    if (found) setChoices(found);
    setFailure(problem);
    setAsking(false);
  };

  // The list is a new one each time the project is read; what it says counts.
  const said = JSON.stringify(start);
  const shown = useRef(said);
  useEffect(() => {
    if (shown.current === said) return;
    shown.current = said;
    if (Object.keys(answers).length > 0) void askWith(answers);
    else setChoices(start);
  });

  return {
    choices, answers, failure, asking,
    answer: (key, value) => void askWith({ ...withoutItsZones(answers, key), [key]: value }),
    take: () => {
      const all = Object.fromEntries(choices.map((choice) => [choice.key, pickedFor(choice, answers)]));
      setAnswers(all);
      return all;
    },
  };
}

/** The answers left once a device is picked again: its zones were picked from
 *  the one before. */
function withoutItsZones(answers: CollectionAnswers, key: string): CollectionAnswers {
  const [kind, device] = key.split(":");
  if (kind !== "device") return answers;
  return Object.fromEntries(Object.entries(answers).filter(([other]) => !other.startsWith(`child:${device}:`)));
}
