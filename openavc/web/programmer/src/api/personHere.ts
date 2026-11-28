/**
 * Saying that somebody is at a Programmer opened through Remote Access.
 *
 * The cloud ends a Remote Access session nobody has used for its idle
 * window, and from the cloud's side of the tunnel a person cannot be told
 * apart from the page's own traffic: the server's heartbeat and this page's
 * answer to it, the state the server pushes, and the requests the Dashboard,
 * Activity and other screens make on their own timers. Only the page sees a
 * person's hand, so the page says so: `person.here` on its socket, which the
 * cloud reads on the way through and the server takes and does nothing with.
 *
 * What counts is a touch, a click, a key or a scroll wheel anywhere on the
 * page, and the same in a panel this page frames (the UI Builder's canvas and
 * its Preview), which posts `openavc:person-here` up to it from this origin.
 * The note goes at most once a minute, the first input after a quiet minute
 * sending it at once; one that could not leave is tried again at the next
 * input.
 *
 * The rule worth knowing before changing anything here: the names, the minute
 * and the inputs are the panel's as well (openavc/web/panel/modules/
 * person_here.js), and `person.here` is the wire contract's
 * (openavc/cloud/wire_tables.py, `tunnel_page_messages`);
 * tests/test_person_here.py holds all three equal.
 */
import { inRemoteSession } from "./auth";
import { send } from "./wsClient";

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

/** Start saying so, on a page opened through Remote Access; nothing on the
 *  system's own address. Returns the function that stops it, or null. */
export function startPersonHere(win: Window = window): (() => void) | null {
  if (!inRemoteSession()) return null;
  return watchForPerson(win, () => send({ type: PERSON_HERE }));
}
