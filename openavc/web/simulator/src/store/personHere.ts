/**
 * Saying that somebody is at the Simulator opened through Remote Access.
 *
 * The cloud ends a Remote Access session nobody has used for its idle window
 * and cannot tell a person from a page's own traffic (this page's device
 * refresh and the updates the simulator pushes), so the page says so:
 * `person.here` on its socket, which the cloud reads on the way through and
 * the simulator ignores, as it ignores everything a page sends it. The watch,
 * its minute and its inputs are the Programmer's (programmer/src/api/
 * personWatch.ts), imported rather than copied: the Docker image builds the
 * two apps side by side, as they sit in the repo.
 */
import { PERSON_HERE, watchForPerson } from "../../../programmer/src/api/personWatch";
import { APP_ROOT } from "./paths";
import { sendIfOpen } from "./useSimStore";

export { PERSON_HERE, PERSON_HERE_EVERY_MS, watchForPerson } from "../../../programmer/src/api/personWatch";

/** Start saying so when the platform is reached through Remote Access
 *  (`root`, the platform's own path, starts /tunnel/); nothing on the
 *  system's own address. Returns the function that stops it, or null. */
export function startPersonHere(root: string = APP_ROOT, win: Window = window): (() => void) | null {
  if (!root.startsWith("/tunnel/")) return null;
  return watchForPerson(win, () => sendIfOpen({ type: PERSON_HERE }));
}
