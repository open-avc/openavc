/**
 * Saying that somebody is at a page opened through Remote Access.
 *
 * The cloud ends a Remote Access session nobody has used for its idle
 * window, and from the cloud's side of the tunnel a person cannot be told
 * apart from the page's own traffic: the server's heartbeat and the page's
 * answer to it, the state the server pushes, the requests a screen makes on
 * its own timer. Only the page sees a person's hand, so the page says so:
 * `person.here` on its own socket, which the cloud reads on the way through
 * and the server takes and does nothing with. The cloud counts the session's
 * idle time from the last one.
 *
 * What counts is a touch, a click, a key or a scroll wheel, anywhere on the
 * page, and a person the page sees some other way (`seen`): a touch inside a
 * frame it hosts, or a message from a control's frame while that frame has
 * focus, the rule the panel's idle timer already keeps (panel.js
 * `_personIsHere`), since nothing done inside a frame reaches this window. The
 * note goes at most once a minute, the first input after a quiet minute sending
 * it at once, so the session's last-used time is right to within that minute. A
 * note that could not leave (the socket was not open) does not count as sent,
 * and the next input tries again.
 *
 * The rule worth knowing before changing anything here: the message's name,
 * the minute and the inputs are the Programmer's as well
 * (openavc/web/programmer/src/api/personHere.ts), and the name is the wire
 * contract's (openavc/cloud/wire_tables.py, `tunnel_page_messages`);
 * tests/test_person_here.py holds all three equal. A panel the Programmer
 * frames (the UI Builder's canvas and its Preview) hands its inputs to the
 * Programmer instead (`PERSON_HERE_TO_BUILDER`), whose page sends the one
 * note for both.
 */

/** The message the page sends on its socket. */
export const PERSON_HERE = 'person.here';

/** The message a panel the Programmer frames posts to it instead. */
export const PERSON_HERE_TO_BUILDER = 'openavc:person-here';

/** The least time between two notes. */
export const PERSON_HERE_EVERY_MS = 60000;

/** What a person does that the page can see. */
export const PERSON_INPUTS = ['pointerdown', 'keydown', 'wheel'];

/**
 * Watch `target` (a window) for a person's input and call `tell()` on it, at
 * most once a minute. `tell` answers whether the note left; one that did not
 * is tried again at the next input. Returns `seen`, for a person the page saw
 * some other way (held to the same minute), and `stop`.
 */
export function watchForPerson(target, tell, now = () => Date.now()) {
    let toldAt = null;
    const seen = () => {
        const at = now();
        if (toldAt !== null && at - toldAt < PERSON_HERE_EVERY_MS) return;
        if (tell()) toldAt = at;
    };
    const options = { capture: true, passive: true };
    for (const type of PERSON_INPUTS) target.addEventListener(type, seen, options);
    const stop = () => {
        for (const type of PERSON_INPUTS) target.removeEventListener(type, seen, options);
    };
    return { seen, stop };
}
