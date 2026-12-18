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
 *
 * With only the self-signed certificate, a reload would land on the
 * certificate's warning, which nobody at a wall panel is there to click
 * through: the plain port closes the socket with SECURE_ONLY_CLOSE and the
 * HTTPS port, and the offline cover says where the panel is served now while
 * the panel keeps asking, in case HTTPS is turned off again.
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

/** The plain port's close for a panel's socket while HTTPS is on with no
 *  certified name, the HTTPS port as its reason
 *  (openavc/redirects.py SECURE_ONLY_CLOSE). */
export const SECURE_ONLY_CLOSE = 4303;

/** The panel's address over HTTPS when `event` says the plain address now
 *  serves only HTTPS, else null. */
export function secureAddress(event, place = window.location) {
    if (event.code !== SECURE_ONLY_CLOSE) return null;
    const port = Number(event.reason);
    if (!isPort(port)) return null;
    return `https://${place.hostname}${port === 443 ? '' : `:${port}`}${place.pathname}`;
}

function isPort(n) {
    return Number.isInteger(n) && n >= 1 && n <= 65535;
}

const USUAL_REASON = 'Reconnecting...';

/** The offline cover's words: where the panel is served now when `address`
 *  is one, else its own. Answers whether it said where. */
export function sayWhereServed(doc, address) {
    const reason = doc.getElementById('offline-reason');
    if (!reason) return Boolean(address);
    if (!address) {
        reason.textContent = USUAL_REASON;
        return false;
    }
    const link = doc.createElement('a');
    link.href = address;
    link.textContent = address;
    reason.replaceChildren(
        'HTTPS was turned on for this system.', doc.createElement('br'), 'Open the panel at ', link,
    );
    return true;
}

/** The offline cover after a drop: where the panel is served now when
 *  `address` is one, else its own words and the reconnect's `attempt`. */
export function sayDropped(doc, address, attempt) {
    const said = sayWhereServed(doc, address);
    const info = doc.getElementById('reconnect-info');
    if (info) info.textContent = said ? '' : `Reconnecting (attempt ${attempt})...`;
}

/** ...and once a socket is served again: its own words, no attempt. */
export function sayServed(doc) {
    sayWhereServed(doc, null);
    const info = doc.getElementById('reconnect-info');
    if (info) info.textContent = '';
}
