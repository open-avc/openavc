/**
 * The system's plain address moved to HTTPS.
 *
 * With HTTPS on and a cloud certificate active, the system's plain HTTP port
 * sends every page to the certificate's name, carrying an approved panel's
 * approval with it, and answers a panel's socket by accepting it and closing
 * it with MOVED_CLOSE. A panel left open on the plain address when HTTPS was
 * turned on would otherwise reconnect there for good; it loads its page
 * again instead, the way it does after a failed start. The Builder's own
 * frame is left to the Programmer around it, and a panel opened through
 * Remote Access never reaches the plain port.
 */

import { basePath } from './base_path.js';
import { SHOW_SERVER_PAGE, afterNotReady } from './not_ready.js';

/** The plain port's close for a panel's socket once HTTPS has a certified
 *  name to send it to (openavc/redirects.py MOVED_CLOSE). */
export const MOVED_CLOSE = 4302;

/**
 * What the panel does after `event` closed its socket: SHOW_SERVER_PAGE for
 * an address that moved, else what afterNotReady says. `embedded`: the panel
 * is the Builder's own frame.
 */
export function afterClose(event, embedded) {
    const moved = event.code === MOVED_CLOSE && !embedded && basePath() === '';
    return moved ? SHOW_SERVER_PAGE : afterNotReady(event, embedded);
}
