/**
 * Saying that somebody is at the Simulator opened through Remote Access.
 *
 * The cloud ends a Remote Access session nobody has used for its idle window
 * and cannot tell a person from a page's own traffic (this page's device
 * refresh and the updates the simulator pushes), so the page says so:
 * `person.here` on its socket, which the cloud reads on the way through and
 * the simulator ignores, as it ignores everything a page sends it. What counts
 * is a touch, a click, a key or a scroll wheel, at most once a minute; a note
 * that could not leave is tried again at the next input.
 *
 * The rule worth knowing before changing anything here: the name, the minute
 * and the inputs are the panel's and the Programmer's as well
 * (openavc/web/panel/modules/person_here.js,
 * openavc/web/programmer/src/api/personHere.ts), and the name is the wire
 * contract's; tests/test_person_here.py holds them equal.
 */
import { APP_ROOT } from "./paths";
import { sendIfOpen } from "./useSimStore";

/** The message the page sends on its socket. */
export const PERSON_HERE = "person.here";

/** The least time between two notes. */
export const PERSON_HERE_EVERY_MS = 60000;

/** What a person does that the page can see. */
export const PERSON_INPUTS = ["pointerdown", "keydown", "wheel"] as const;

/** Watch `win` for a person's input and call `tell()` on it, at most once a
 *  minute; `tell` answers whether the note left. Returns the function that
 *  stops watching. */
export function watchForPerson(
  win: Window,
  tell: () => boolean,
  now: () => number = () => Date.now(),
): () => void {
  let toldAt: number | null = null;
  const seen = () => {
    const at = now();
    if (toldAt !== null && at - toldAt < PERSON_HERE_EVERY_MS) return;
    if (tell()) toldAt = at;
  };
  const options = { capture: true, passive: true };
  for (const type of PERSON_INPUTS) win.addEventListener(type, seen, options);
  return () => {
    for (const type of PERSON_INPUTS) win.removeEventListener(type, seen, options);
  };
}

/** Start saying so when the platform is reached through Remote Access
 *  (`root`, the platform's own path, starts /tunnel/); nothing on the
 *  system's own address. Returns the function that stops it, or null. */
export function startPersonHere(root: string = APP_ROOT, win: Window = window): (() => void) | null {
  if (!root.startsWith("/tunnel/")) return null;
  return watchForPerson(win, () => sendIfOpen({ type: PERSON_HERE }));
}
