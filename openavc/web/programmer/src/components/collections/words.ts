/** What the collection screens call things, so each says it the same way. */
import type { AddedCollection, CollectionHolds, PartKind } from "../../api/collectionsClient";
import { matchesSearch } from "../shared/searchWords";

const KINDS: [PartKind, string, string][] = [
  ["page", "page", "pages"],
  ["control", "control", "controls"],
  ["macro", "macro", "macros"],
  ["script", "script", "scripts"],
  ["variable", "variable", "variables"],
  ["image", "image", "images"],
  ["theme", "theme", "themes"],
];

const KIND_TITLES: Record<PartKind, string> = {
  page: "Pages", control: "Controls", macro: "Macros", script: "Scripts", variable: "Variables", image: "Images",
  theme: "Themes",
};

/** Parts by their kind, under what several of that kind are called. */
export function byKind<T extends { kind: PartKind }>(parts: T[]): { title: string; parts: T[] }[] {
  return KINDS.map(([kind]) => ({ title: KIND_TITLES[kind], parts: parts.filter((part) => part.kind === kind) }))
    .filter((group) => group.parts.length > 0);
}


/** Of one its driver came with. */
export const CHANGED_HERE = "Changed on this system since it came with the driver.";

/** "2 pages, 1 macro". */
export function holdsWords(counts: CollectionHolds["counts"]): string {
  return KINDS.filter(([kind]) => counts[kind] > 0)
    .map(([kind, one, many]) => `${counts[kind]} ${counts[kind] === 1 ? one : many}`)
    .join(", ");
}

type Whereabouts = Pick<AddedCollection, "pages" | "uses"> & Partial<Pick<AddedCollection, "driver">>;

/** Which of several one is, when nothing else tells them apart. */
export function whichOne(one: AddedCollection, all: AddedCollection[]): string {
  const same = all.filter((other) => other.name === one.name && whereItIs(other) === whereItIs(one));
  return same.length > 1 ? `${same.indexOf(one) + 1} of ${same.length} that are alike.` : "";
}

/** "On Home. Uses East Mixer, Patio (zone 03)." tells one from another added
 *  from the same collection, and the driver it came with is named. */
export function whereItIs({ pages, uses, driver }: Whereabouts): string {
  return [
    pages.length > 0 && `On ${pages.join(", ")}.`, uses.length > 0 && `Uses ${uses.join(", ")}.`, driver && `From the ${driver} driver.`,
  ].filter(Boolean).join(" ");
}

/** The drivers its devices use, each once: "Acme Widget, Acme Mixer". */
export function driversOf(devices: CollectionHolds["devices"]): string {
  return [...new Set(devices.map((d) => d.driver_name || d.driver))].join(", ");
}

/** Whether what was typed finds it: by its name, what it says of itself, the
 *  devices it uses and the driver it is in. */
export function foundBy(
  collection: { name: string; description: string } & Pick<CollectionHolds, "devices">,
  query: string,
  driver = "",
): boolean {
  const devices = collection.devices.flatMap((d) => [d.name, d.driver_name, d.driver]);
  return matchesSearch([collection.name, collection.description, driver, ...devices], query);
}
