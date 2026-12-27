/**
 * The system's certificate, met again before the panel's socket is.
 *
 * With HTTPS on and the certificate a system makes for itself, the panel app
 * answers for that certificate against the one it trusted when it paired. The
 * Android app is asked only when a page or a request meets the certificate; a
 * socket that meets one the app has not answered for is refused, with nothing
 * said to the page. A system signs its certificate again when it gains an
 * address and when the certificate is due for renewal, so a panel left open
 * would be refused on every reconnect until somebody touched Retry Now.
 *
 * So over HTTPS a request goes out before each reconnect, and the socket opens
 * once it is answered. What the answer says does not matter, and neither does
 * having none: after ANSWER_WITHIN_MS the socket is tried all the same.
 */

import { basePath } from './base_path.js';

/** How long a reconnect waits for the request before it goes on. */
export const ANSWER_WITHIN_MS = 3000;

/** Call `connect` once the certificate has been met: at once on a plain
 *  address, which has none. */
export function afterCertificate(connect) {
    if (window.location.protocol !== 'https:') {
        connect();
        return;
    }
    const request = new AbortController();
    const limit = setTimeout(() => request.abort(), ANSWER_WITHIN_MS);
    fetch(`${basePath()}/api/health`, { cache: 'no-store', signal: request.signal })
        .catch(() => { /* no answer: the socket is tried all the same */ })
        .then(() => {
            clearTimeout(limit);
            connect();
        });
}
