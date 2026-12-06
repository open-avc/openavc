/** The server's defaults for where it listens: the HTTP port, the HTTPS port,
 *  and the HTTP port's redirect to HTTPS, which is on unless saved off.
 *
 *  An address built from a saved or unsaved setting that leaves one out uses
 *  these. Where the server is listening now is its own answer (the status's
 *  `listen`, the config's `_listen`), which needs none of them. Copies of
 *  `system_config.py`'s DEFAULTS, held to them by a test. */

export const DEFAULT_HTTP_PORT = 8080;
export const DEFAULT_TLS_PORT = 8443;
export const DEFAULT_REDIRECT_HTTP = true;

/** The HTTPS port, as saved or on screen. */
export function tlsPortOf(tls: { port?: number | null } | null | undefined): number {
  return tls?.port ?? DEFAULT_TLS_PORT;
}

/** The HTTP port, as saved or on screen. */
export function httpPortOf(network: { http_port?: number | null } | null | undefined): number {
  return network?.http_port ?? DEFAULT_HTTP_PORT;
}

/** Whether the HTTP port redirects to HTTPS, as saved or on screen. */
export function redirectsHttp(tls: { redirect_http?: boolean | null } | null | undefined): boolean {
  return tls?.redirect_http ?? DEFAULT_REDIRECT_HTTP;
}
