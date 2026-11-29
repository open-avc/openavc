/**
 * The watch for a person at a page opened through Remote Access, shared by the
 * Programmer (api/personHere.ts) and the Simulator (its store/personHere.ts,
 * which imports this file): the message's name, the minute, the inputs that
 * count, and the watch itself. No imports, so the Simulator's build takes it
 * as it is. The panel keeps its own copy (openavc/web/panel/modules/
 * person_here.js, plain JS with no build); tests/test_person_here.py holds the
 * two equal and the name to the wire contract's.
 */

/** The message the page sends on its socket. */
export const PERSON_HERE = "person.here";

/** The message a panel this page frames posts to it instead. */
export const PERSON_HERE_FROM_PANEL = "openavc:person-here";

/** The least time between two notes. */
export const PERSON_HERE_EVERY_MS = 60000;

/** What a person does that the page can see. */
export const PERSON_INPUTS = ["pointerdown", "keydown", "wheel"] as const;

/** True for a framed panel's word, posted from this page's own origin. */
function fromFramedPanel(win: Window, event: MessageEvent): boolean {
  if (event.origin !== win.location.origin || event.source === win) return false;
  const data: unknown = event.data;
  return typeof data === "object" && data !== null
    && (data as { type?: unknown }).type === PERSON_HERE_FROM_PANEL;
}

/**
 * Watch `win` for a person's input, its own or a framed panel's, and call
 * `tell()` on it, at most once a minute. `tell` answers whether the note
 * left. Returns the function that stops watching.
 */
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
  const onMessage = (event: MessageEvent) => {
    if (fromFramedPanel(win, event)) seen();
  };
  const options = { capture: true, passive: true };
  for (const type of PERSON_INPUTS) win.addEventListener(type, seen, options);
  win.addEventListener("message", onMessage);
  return () => {
    for (const type of PERSON_INPUTS) win.removeEventListener(type, seen, options);
    win.removeEventListener("message", onMessage);
  };
}
