/**
 * Authentication for the Programmer SPA.
 *
 * The browser never keeps the admin password. The login screen exchanges it
 * for a short-lived session token (POST /api/auth/session) and only that
 * token is cached, in sessionStorage:
 *   - A global fetch interceptor adds `Authorization: Bearer <token>` to
 *     every same-origin /api request.
 *   - The WebSocket client sends the token via the `auth.bearer.<token>`
 *     Sec-WebSocket-Protocol subprotocol (browsers can't set headers on
 *     WebSocket upgrades).
 *   - A 401 on any of those clears the cache and dispatches
 *     `openavc:auth-required` so the App can drop back to the login screen.
 *     The mint endpoint itself is the exception: its 401 means the password
 *     just typed was wrong, not that a session died.
 *
 * The server invalidates tokens on password change and restart, and expiry
 * is sliding — an active session stays signed in, an idle one ages out.
 */

import { CLIENT_HEADER, CLIENT_ID } from "./clientId";
import { getTunnelPrefix } from "./base";

/** A panel the UI Builder embeds reads this same key and sends the same two
 *  forms as getAuthHeader and getAuthSubprotocols below
 *  (openavc/web/panel/modules/session.js): a change here changes it there,
 *  and tests/test_session_bridge_parity.py fails until it does. */
const STORAGE_KEY = "openavc.programmer.session";

/** Pre-token versions stored `{user, pass}` under this key. Never read it —
 *  just make sure no raw password lingers in the browser after an upgrade. */
const LEGACY_STORAGE_KEY = "openavc.programmer.auth";

export function getSessionToken(): string | null {
  try {
    sessionStorage.removeItem(LEGACY_STORAGE_KEY);
    const token = sessionStorage.getItem(STORAGE_KEY);
    return token || null;
  } catch {
    return null;
  }
}

export function hasSession(): boolean {
  return getSessionToken() !== null;
}

export function setSessionToken(token: string): void {
  sessionStorage.setItem(STORAGE_KEY, token);
}

export function clearSession(): void {
  try {
    sessionStorage.removeItem(STORAGE_KEY);
    sessionStorage.removeItem(LEGACY_STORAGE_KEY);
  } catch {
    /* storage unavailable — nothing cached anyway */
  }
}

export function getAuthHeader(): string | null {
  const token = getSessionToken();
  return token ? `Bearer ${token}` : null;
}

/**
 * Returns the WebSocket subprotocol array carrying the session token, or
 * undefined when signed out. Tokens are URL-safe base64, which is already
 * valid subprotocol grammar — no extra encoding needed.
 */
export function getAuthSubprotocols(): string[] | undefined {
  const token = getSessionToken();
  return token ? [`auth.bearer.${token}`] : undefined;
}

/**
 * Exchange the password for a session token and cache it. The password
 * lives only in this call — it is sent once, as Basic auth, to the mint
 * endpoint and never stored.
 */
export async function loginWithPassword(
  user: string,
  pass: string,
): Promise<{ ok: boolean; status: number; why?: string }> {
  const res = await fetch(`${getTunnelPrefix()}/api/auth/session`, {
    method: "POST",
    headers: {
      Authorization:
        "Basic " + btoa(unescape(encodeURIComponent(`${user}:${pass}`))),
    },
  });
  if (!res.ok) return { ok: false, status: res.status, why: await whyNobodyCanSignIn(res) };
  const data = await res.json();
  if (typeof data?.token !== "string" || !data.token) {
    return { ok: false, status: res.status };
  }
  setSessionToken(data.token);
  return { ok: true, status: res.status };
}

/** The server's sentence when it cannot read its settings file, so no
 *  password would work; undefined for any other refusal. */
async function whyNobodyCanSignIn(res: Response): Promise<string | undefined> {
  if (res.status !== 503) return undefined;
  const body = await res.json().catch(() => null);
  return body?.code === "settings_unreadable" ? body.detail : undefined;
}

/** Revoke the session server-side, then forget it locally. */
export async function logout(): Promise<void> {
  const header = getAuthHeader();
  if (header) {
    try {
      await fetch(`${getTunnelPrefix()}/api/auth/session`, {
        method: "DELETE",
        headers: { Authorization: header },
      });
    } catch {
      /* offline logout still clears the local session */
    }
  }
  clearSession();
}

/**
 * The admin-password floor, mirrored from `password_too_short` in
 * `openavc/api/auth.py`, which is the authority: first-run setup and the
 * Settings save both refuse a shorter password with this sentence. The copy
 * here only lets a form say so before it sends.
 */
export const PASSWORD_MIN_LENGTH = 8;
export const PASSWORD_TOO_SHORT = `Password must be at least ${PASSWORD_MIN_LENGTH} characters.`;

/**
 * Whether a password typed into Settings would be refused for length. Measured
 * trimmed, because the trimmed value is what the server stores. Empty is not
 * "too short" here: in Settings it removes the password.
 */
export function passwordTooShortToSave(typed: string): boolean {
  const stored = typed.trim();
  return stored.length > 0 && stored.length < PASSWORD_MIN_LENGTH;
}

/**
 * Fires when the server responds 401 to an authenticated request, telling
 * the App to clear state and show the login screen.
 */
export const AUTH_REQUIRED_EVENT = "openavc:auth-required";

/** What AUTH_REQUIRED_EVENT carries: whether this tab held a session. */
export interface AuthRequiredDetail {
  /** False when the tab never signed in: the instance has just started
   * requiring a password (set in Settings, here or elsewhere), so nothing
   * of the user's ended. */
  hadSession: boolean;
}

/** Drop the cached credential and bring up the sign-in screen, saying
 * whether a session was held when the request was refused. */
export function requestSignIn(): void {
  const detail: AuthRequiredDetail = { hadSession: hasSession() };
  clearSession();
  window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT, { detail }));
}

/**
 * Fires once when the Remote Access session this tab was opened through has
 * ended, telling the App to say so instead of offering a sign-in that cannot
 * help: the password is the system's, and the refusal came from the cloud.
 */
export const REMOTE_SESSION_ENDED_EVENT = "openavc:remote-session-ended";

/** True when this tab was opened through the cloud's Remote Access
 * (`/tunnel/<id>/programmer/`). */
export function inRemoteSession(): boolean {
  return getTunnelPrefix().startsWith("/tunnel/");
}

let remoteSessionEnded = false;

/** Whether this tab has learned that its Remote Access session ended. */
export function hasRemoteSessionEnded(): boolean {
  return remoteSessionEnded;
}

/**
 * True when `res` is the cloud refusing a request for a Remote Access session
 * that is gone, rather than the system answering it. The system's API answers
 * every error as JSON; the cloud's tunnel refusals are bare text: a 404 for a
 * session that was closed or timed out, a 401 for an access token that is
 * missing or expired, and a 403 saying remote access ended when the account
 * lost it. Its other 403 (a request outside the session's scope) and its 502
 * (the system is not connected) leave the session standing. The same rule as
 * the panel's isEndedRemoteSession (openavc/web/panel/modules/access.js); both
 * are tested on the same cases, tests/fixtures/remote_session_ended_cases.json.
 */
export async function isEndedRemoteSession(res: Response): Promise<boolean> {
  if (!inRemoteSession()) return false;
  if (res.status !== 401 && res.status !== 403 && res.status !== 404) return false;
  if ((res.headers.get("content-type") || "").includes("json")) return false;
  if (res.status !== 403) return true;
  try {
    return (await res.clone().text()).startsWith("Remote access ended");
  } catch {
    return false;
  }
}

/** This tab's Remote Access session is gone: say so once. */
export function endRemoteSession(): void {
  if (remoteSessionEnded) return;
  remoteSessionEnded = true;
  window.dispatchEvent(new CustomEvent(REMOTE_SESSION_ENDED_EVENT));
}

/**
 * True when `url` is the session-mint endpoint — the one door whose 401 means
 * "that password is wrong", not "the credential you were holding is dead".
 *
 * `loginWithPassword` posts the typed password here as Basic auth, so a typo
 * comes back 401 like any other refusal. Routing that through
 * AUTH_REQUIRED_EVENT made the sign-in screen announce "Your session ended."
 * to somebody who had never had a session, directly above the correct
 * "Wrong username or password" — two sentences disagreeing about the cause on
 * the first screen a new user sees.
 *
 * Matched by path, which also covers the DELETE (logout): a session already
 * gone when you asked to leave is not worth a banner, and `logout()` clears
 * the session itself.
 */
function isCredentialMintUrl(url: string, baseHref: string): boolean {
  try {
    return new URL(url, baseHref).pathname.endsWith("/api/auth/session");
  } catch {
    return false;
  }
}

/**
 * True when `url` resolves (against `baseHref`) to the same origin AND an
 * /api path — /api, /api/..., or /tunnel/<id>/api/....
 *
 * The origin anchor is the security boundary: the credential must never ride
 * a request to another host, no matter what that URL's path looks like. A
 * path-only match would attach the session token to e.g.
 * https://elsewhere.example/api/... issued by any script running in the SPA
 * (a plugin UI bundle, injected code). Unparseable URLs get no credential.
 *
 * Exported for tests; the interceptor binds baseHref to the live location.
 */
export function isSameOriginApiUrl(url: string, baseHref: string): boolean {
  let base: URL;
  let resolved: URL;
  try {
    base = new URL(baseHref);
    resolved = new URL(url, base);
  } catch {
    return false;
  }
  if (resolved.origin !== base.origin) return false;
  return /(^|\/)api(\/|$)/.test(resolved.pathname);
}

let installed = false;

/**
 * Patches the global `fetch` so every /api request carries an Authorization
 * header derived from the cached session token. Call once at app startup.
 */
export function installFetchAuth(): void {
  if (installed) return;
  installed = true;

  const original = window.fetch.bind(window);

  window.fetch = async (input, init) => {
    let url: string;
    if (typeof input === "string") {
      url = input;
    } else if (input instanceof URL) {
      url = input.toString();
    } else {
      url = input.url;
    }

    const attach = isSameOriginApiUrl(url, window.location.href);
    let finalInit = init;

    if (attach) {
      const headers = new Headers(
        init?.headers ??
          (input instanceof Request ? input.headers : undefined),
      );
      const auth = getAuthHeader();
      if (auth && !headers.has("Authorization")) {
        headers.set("Authorization", auth);
      }
      // Names this tab, so the project.reloaded echo of an edit made here
      // is recognisable as our own (api/clientId.ts).
      if (!headers.has(CLIENT_HEADER)) {
        headers.set(CLIENT_HEADER, CLIENT_ID);
      }
      finalInit = { ...(init || {}), headers };
    }

    const res = await original(input, finalInit);

    // Checked before the 401 below: a Remote Access session that ended is
    // refused by the cloud, and the sign-in screen would ask for a password
    // that cannot bring it back.
    if (attach && await isEndedRemoteSession(res)) {
      endRemoteSession();
      return res;
    }

    // A refused attempt to GET a credential must not destroy the one we hold,
    // and must not be reported as an expiry — see isCredentialMintUrl.
    if (
      attach &&
      res.status === 401 &&
      !isCredentialMintUrl(url, window.location.href)
    ) {
      requestSignIn();
    }

    return res;
  };
}

/** What `probeAuth` found: which screen to show, and for "not_its_name" the
 *  server's sentence saying where to open the Programmer instead. */
export interface AuthProbe {
  state: "ok" | "setup" | "required" | "error" | "not_its_name";
  message?: string;
}

/**
 * Asks the server whether a password is configured. We use this dedicated
 * endpoint instead of probing a protected route because browsers auto-attach
 * cached HTTP Basic credentials to fetches — that would make a protected
 * endpoint return 200 even when the SPA has no usable session of its own
 * (which it needs for the WebSocket handshake).
 *
 * The state is:
 *   - "ok"       — no credential configured and anonymous allowed; skip login
 *   - "setup"    — unclaimed shipped instance; show the first-run setup screen
 *   - "required" — a credential is set; show the login screen
 *   - "not_its_name" — no credential, and this page was opened at a name the
 *                  system does not answer to; show `message`
 *   - "error"    — network error; show the login screen so the user can retry
 */
export async function probeAuth(): Promise<AuthProbe> {
  try {
    const prefix = window.location.pathname.split("/programmer")[0] || "";
    const res = await fetch(`${prefix}/api/auth/required`, { method: "GET" });
    if (!res.ok) return { state: "ok" }; // older servers without the endpoint — assume open
    const data = await res.json();
    // `state` is the modern signal; fall back to the boolean for older servers.
    const state = PROBED_STATES[String(data?.state)] ?? (data?.required ? "required" : "ok");
    return { state, message: data?.message };
  } catch {
    return { state: "error" };
  }
}

/** The answers to `/api/auth/required` that name a screen of their own. */
const PROBED_STATES: Record<string, AuthProbe["state"]> = {
  setup: "setup",
  required: "required",
  not_its_name: "not_its_name",
};
