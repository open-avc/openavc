import type { ProjectConfig, UIElement } from "./types";
import { request } from "./base";

/**
 * What the platform says of live names (`openavc/ui/live_names.py`) to an
 * editor holding a project nobody has saved yet: what a panel is sent beside
 * each one's key, for the canvas, and whose name a control can show.
 */

/** What is beside a live name's key: the name typed in the project, and the
 *  words that are only a type and number. Empty for a key that is no child
 *  entity's name. */
export interface BesideName {
  typed?: string;
  not_names?: string[];
}

/** One child entity's name: its key, what it is called with its type and
 *  number, and the device it is in. */
export interface NameChoice {
  key: string;
  words: string;
  device: string;
}

/** What a control being edited is offered: names for itself, the likeliest
 *  first; the one each of its options or items stands for; every one in the
 *  project, where it or its rows name none yet; and whose each key it has is. */
export interface NameChoices {
  choices: NameChoice[];
  rows: (NameChoice | null)[];
  every: NameChoice[];
  chosen: Record<string, NameChoice | null>;
}

export function listNameChoices(element: UIElement, chosen: string[]): Promise<NameChoices> {
  return request("/ui/live-names/choices", { method: "POST", body: JSON.stringify({ element, chosen }) });
}

/** What is beside each key, kept for as long as the project says the same of it. */
const known = new Map<string, BesideName>();
const KNOWN_LIMIT = 2000;

/** The child entity a key may be the name of: `device.<id>.<type>.<child>.<variable>`. */
function childOf(key: string): [string, string, string] | null {
  const [scope, device, type, child, variable, ...more] = key.split(".");
  return scope === "device" && variable && more.length === 0 ? [device, type, child] : null;
}

/** What the project on screen says of the child entity a key is the name of:
 *  its device's driver, and the name typed for it. */
function saidOf(key: string, project: ProjectConfig): { driver?: string; typed: string } {
  const [id, type, child] = childOf(key)!;
  const device = project.devices?.find((one) => one.id === id);
  return { driver: device?.driver, typed: device?.child_entities?.[type]?.[child]?.label?.trim() ?? "" };
}

const restsOn = (key: string, project: ProjectConfig) => JSON.stringify([key, saidOf(key, project)]);

/**
 * What a panel showing `project` is sent beside each of `keys`. Only the keys
 * that can be a child entity's name are asked about, each once: an answer is
 * kept when the platform knows the driver and has the same name typed as the
 * project on screen. Keys that could not be asked about have nothing beside them.
 */
export async function besideNamesOf(project: ProjectConfig, keys: string[]): Promise<Map<string, BesideName>> {
  const asked = [...new Set(keys)].filter(childOf);
  const missing = asked.filter((key) => !known.has(restsOn(key, project)));
  const fresh = missing.length > 0 ? await ask(missing) : {};
  for (const key of missing) {
    const beside = fresh[key];
    if (beside?.not_names && (beside.typed ?? "") === saidOf(key, project).typed) remember(restsOn(key, project), beside);
  }
  return new Map(asked.map((key) => [key, known.get(restsOn(key, project)) ?? fresh[key] ?? {}]));
}

async function ask(keys: string[]): Promise<Partial<Record<string, BesideName>>> {
  try {
    return (await request<{ names: Record<string, BesideName> }>(
      "/ui/live-names", { method: "POST", body: JSON.stringify({ keys }) },
    )).names;
  } catch {
    return {}; // The canvas draws the device's own names, or the labels.
  }
}

function remember(said: string, beside: BesideName): void {
  known.set(said, beside);
  if (known.size > KNOWN_LIMIT) known.delete(known.keys().next().value!);
}
