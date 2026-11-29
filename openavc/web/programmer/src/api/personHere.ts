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
 * The names, the minute, the inputs and the watch are api/personWatch.ts,
 * which the Simulator shares; the panel keeps its own copy, and `person.here`
 * is the wire contract's (openavc/cloud/wire_tables.py,
 * `tunnel_page_messages`); tests/test_person_here.py holds them equal.
 */
import { inRemoteSession } from "./auth";
import { PERSON_HERE, watchForPerson } from "./personWatch";
import { send } from "./wsClient";

export {
  PERSON_HERE,
  PERSON_HERE_EVERY_MS,
  PERSON_HERE_FROM_PANEL,
  PERSON_INPUTS,
  watchForPerson,
} from "./personWatch";

/** Start saying so, on a page opened through Remote Access; nothing on the
 *  system's own address. Returns the function that stops it, or null. */
export function startPersonHere(win: Window = window): (() => void) | null {
  if (!inRemoteSession()) return null;
  return watchForPerson(win, () => send({ type: PERSON_HERE }));
}
