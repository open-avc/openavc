import { useEffect, useState } from "react";
import { listNameChoices, type NameChoice, type NameChoices } from "../../../api/liveNames";
import type { UIElement } from "../../../api/types";
import { useConnectionStore } from "../../../store/connectionStore";
import { liveNameKeys } from "../liveName";

const NONE: NameChoices = { choices: [], rows: [], every: [], chosen: {} };
/** How long typing has to pause before the platform is asked again. */
const PAUSE_MS = 150;

/**
 * Whose names a control and each of its rows can show, asked of the platform
 * again when what the control does changes, and when one of those names does.
 * Nothing is offered until it answers, or where it cannot be asked.
 */
export function useNameChoices(element: UIElement): NameChoices {
  const [found, setFound] = useState<NameChoices>(NONE);
  const asked = JSON.stringify({
    id: element.id, type: element.type, bindings: element.bindings,
    options: element.options, items: element.items, matrix_config: element.matrix_config,
  });
  const names = useConnectionStore((s) => JSON.stringify(keysOf(found).map((key) => s.liveState[key] ?? null)));
  useEffect(() => {
    let stale = false;
    const timer = setTimeout(() => {
      const control = JSON.parse(asked) as UIElement;
      listNameChoices(control, liveNameKeys(control)).then((next) => { if (!stale) setFound(next); }, () => {});
    }, PAUSE_MS);
    return () => { stale = true; clearTimeout(timer); };
  }, [asked, names]);
  return found;
}

function keysOf({ choices, rows, chosen }: NameChoices): string[] {
  return [...choices, ...rows, ...Object.values(chosen)].flatMap((one) => one?.key ?? []);
}

/** Each of `offered` once. */
export function eachOnce(offered: (NameChoice | null)[]): NameChoice[] {
  return [...new Map(offered.flatMap((one) => (one ? [[one.key, one] as const] : []))).values()];
}

/** The one of `offered` a name stands beside without being it: another of the
 *  same type on the same device, as when a button is given another source after
 *  its name was chosen. None while the name is one of those offered. */
export function notTheOne(key: string, offered: NameChoice[]): NameChoice | undefined {
  if (!key || offered.some((one) => one.key === key)) return undefined;
  const kind = (of: string) => of.split(".").slice(0, 3).join(".");
  return offered.find((one) => kind(one.key) === kind(key));
}
