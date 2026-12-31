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
];

export const KIND_TITLES: Record<string, string> = {
  page: "Pages", control: "Controls", macro: "Macros", script: "Scripts", variable: "Variables", image: "Images",
};

/** "2 pages, 1 macro". */
export function holdsWords(counts: CollectionHolds["counts"]): string {
  return KINDS.filter(([kind]) => counts[kind] > 0)
    .map(([kind, one, many]) => `${counts[kind]} ${counts[kind] === 1 ? one : many}`)
    .join(", ");
}

/** "On Home. Uses East Mixer, Patio (zone 03)." tells one from another added
 *  from the same collection. */
export function whereItIs({ pages, uses }: Pick<AddedCollection, "pages" | "uses">): string {
  return [pages.length > 0 && `On ${pages.join(", ")}.`, uses.length > 0 && `Uses ${uses.join(", ")}.`].filter(Boolean).join(" ");
}

/** The drivers its devices use, each once: "Acme Widget, Acme Mixer". */
export function driversOf(devices: CollectionHolds["devices"]): string {
  return [...new Set(devices.map((d) => d.driver_name || d.driver))].join(", ");
}

/** Whether what was typed finds it: by its name, what it says of itself, and
 *  the devices it uses. */
export function foundBy(
  collection: { name: string; description: string } & Pick<CollectionHolds, "devices">,
  query: string,
): boolean {
  const devices = collection.devices.flatMap((d) => [d.name, d.driver_name, d.driver]);
  return matchesSearch([collection.name, collection.description, ...devices], query);
}
