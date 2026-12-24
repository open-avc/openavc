/**
 * The icon the panel has that a name it lacks most likely meant.
 *
 * Mirrors `closest_icon` in openavc/ui/review_icons.py, which says why the rule
 * is written out; tests/fixtures/closest_icon_cases.json holds the two together.
 */

import { OLD_ICON_NAMES, SPRITE_ICON_NAMES } from "./spriteIconNames";

/** Every name the panel draws: its sprite's own, and Lucide's old names. */
export const PANEL_ICON_NAMES: ReadonlySet<string> = new Set([...SPRITE_ICON_NAMES, ...OLD_ICON_NAMES]);

/** Words that say where or which way, in many icons' names: sharing only one
 *  of these is not being alike. */
const PLACE_WORDS = new Set(["on", "off", "in", "out", "up", "down", "left", "right"]);

/** The shortest name read as another with one letter wrong: in a shorter one,
 *  one letter is most of the word. */
const SLIP_LENGTH = 4;

/** What an icon is ranked by, its first entry first; the smallest is the closest. */
type Rank = readonly (number | string)[];

/** `VolumeX`, `Volume X` and `volume_x` as `volume-x`. */
function asThePanelSpells(name: string): string {
  return name
    .replace(/([a-z0-9])([A-Z])/g, "$1-$2")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

/** One letter added, dropped or changed, or two side by side swapped, past a
 *  first letter they share. */
function oneSlipApart(name: string, other: string): boolean {
  const differs = [...name].findIndex((letter, i) => letter !== other[i]);
  const at = differs < 0 ? name.length : differs;
  const mine = name.slice(at);
  const its = other.slice(at);
  const swapped = mine.charAt(1) + mine.charAt(0) + mine.slice(2);
  const slips = [mine.slice(1) === its, mine === its.slice(1), mine.slice(1) === its.slice(1), swapped === its];
  return at > 0 && slips.includes(true);
}

/** Smallest for the icon most like `words`: the most words shared over words of
 *  its own, then the one starting as they do, then the shortest. */
function likeness(words: string[], icon: string): Rank {
  const its = icon.split("-");
  const shared = its.filter((word) => words.includes(word)).length;
  return [its.length - 2 * shared, its[0] === words[0] ? 0 : 1, its.length, icon.length, icon];
}

function inOrder(a: Rank, b: Rank): number {
  const at = a.findIndex((value, i) => value !== b[i]);
  if (at < 0) return 0;
  return a[at] < b[at] ? -1 : 1;
}

/** The offered icon that `fits` and ranks smallest, or null when none fits. */
function firstOffered(fits: (icon: string) => boolean, rank: (icon: string) => Rank): string | null {
  return SPRITE_ICON_NAMES.filter(fits).sort((a, b) => inOrder(rank(a), rank(b)))[0] ?? null;
}

/** The icon the panel has that `name` most likely meant, or null when none is
 *  close. Spelled the panel's way it may be one already. Else an icon the
 *  picker offers one slip away, and else one whose first word is a word of the
 *  name: a match further in reads `close` as `panel-top-close`. */
export function closestIcon(name: string): string | null {
  const spelled = asThePanelSpells(name);
  if (PANEL_ICON_NAMES.has(spelled)) return spelled;
  const words = spelled.split("-");
  const telling = words.filter((word) => word.length > 1 && !PLACE_WORDS.has(word));
  return (
    firstOffered((icon) => spelled.length >= SLIP_LENGTH && oneSlipApart(spelled, icon), (icon) => [icon.length, icon]) ??
    firstOffered((icon) => telling.includes(icon.split("-")[0]), (icon) => likeness(words, icon))
  );
}
