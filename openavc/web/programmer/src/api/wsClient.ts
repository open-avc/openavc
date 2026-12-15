import {
  endRemoteSession,
  getAuthSubprotocols,
  hasRemoteSessionEnded,
  hasSession,
  inRemoteSession,
  requestSignIn,
} from "./auth";
import { BASE } from "./base";

type MessageHandler = (msg: Record<string, unknown>) => void;
type LifecycleHandler = () => void;

/** How a socket closed, as the browser reports it. */
export interface SocketClose {
  code: number;
  reason: string;
}
type DisconnectHandler = (close: SocketClose) => void;

/** The server's close for a socket it is not ready to serve: still
 *  starting, failed to start, or stopping. The reason is that phase, as
 *  /api/startup-status names it (middleware/startup_splash.py). */
export const NOT_READY_CLOSE = 4503;
/** The close code the cloud ends a Remote Access session's sockets with, the
 *  wire contract's `session_ended` code. Only the cloud sends it: the system's
 *  own close codes pass through the tunnel as they are, and none of them is
 *  this one. The same code as the panel's REMOTE_SESSION_ENDED_CLOSE
 *  (openavc/web/panel/modules/access.js); both are tested on the same cases,
 *  tests/fixtures/remote_session_ended_cases.json. */
export const REMOTE_SESSION_ENDED_CLOSE = 4004;
/** The server's close for a socket opened by a page at an address it does
 *  not take for its own (api/panel_access.py, another_page_refused). The
 *  Programmer sees it only behind a proxy that does not pass on the address
 *  the browser opened, and no retry changes that. */
export const ANOTHER_PAGE_CLOSE = 4015;

/** True when this tab's socket closed because the Remote Access session it
 *  came through ended: the cloud's own code says so, with no question asked. */
export function isEndedRemoteClose(code: number): boolean {
  return inRemoteSession() && code === REMOTE_SESSION_ENDED_CLOSE;
}
/** How often a socket the server turned away while starting tries again: a
 *  start takes seconds, so not the growing wait a dropped network gets. */
const STARTING_RETRY_DELAY = 1000;

let socket: WebSocket | null = null;
/** The server has served `socket` (its first message arrived). */
let served = false;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let reconnectDelay = 2000;
const MAX_RECONNECT_DELAY = 15000;
let handlers: MessageHandler[] = [];
let connectHandlers: LifecycleHandler[] = [];
let disconnectHandlers: DisconnectHandler[] = [];
/** True once any WS attempt has reached the OPEN state. Used to distinguish
 *  "server rejected us" (probably auth) from "connection dropped mid-session". */
let everConnected = false;

/** Consecutive pre-open 1006 closes. A 1006 before we ever open is ambiguous
 *  (proxy-level 401 vs. a server that isn't up yet); we retry with backoff and
 *  only conclude an auth failure once it persists, so a slow-starting server
 *  doesn't wipe valid credentials. */
let preOpenFailures = 0;
const MAX_PREOPEN_RETRIES = 3;

/** Queue for messages sent while disconnected (commands only, capped). */
const MAX_SEND_QUEUE = 50;
let sendQueue: Record<string, unknown>[] = [];

function getWsUrl(): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  // Derive WS path relative to page so tunneled remote access works.
  // /tunnel/{id}/programmer/ → /tunnel/{id}/ws
  // /programmer/ → /ws
  const pathParts = window.location.pathname.split("/programmer");
  const basePath = pathParts[0] || "";
  return `${proto}//${window.location.host}${basePath}/ws?client=programmer`;
}

/** Clear cached credentials and ask the App to show the login screen. */
function requestLogin(code: number): void {
  console.warn(`[WS] Connection rejected (code ${code}); requesting login`);
  requestSignIn();
}

/**
 * Ask REST whether this tab's session is still good, after a reconnect failed.
 *
 * A reconnect that fails once we have been connected is ambiguous in the same
 * way a pre-open failure is: the server may be restarting, or it may be back up
 * and refusing this tab because the restart dropped every in-memory session
 * token. The browser cannot tell them apart. The server rejects an
 * unauthenticated upgrade before accepting it, so the handshake ends as a plain
 * HTTP 403 and the browser reports close code 1006 with no message, which is
 * also what an unreachable port produces.
 *
 * A REST call answers with a status code instead. The fetch interceptor in
 * api/auth.ts turns a 401 into the sign-in screen, so one authenticated GET is
 * the whole mechanism; a server that is still down rejects the fetch, which
 * says nothing about the session and is ignored. Without this the tab retries
 * the handshake forever behind a red status dot, and the user learns the
 * session died from whatever they do next, usually the autosave carrying their
 * work.
 *
 * Through Remote Access there may be no session token at all (the cloud
 * vouches for the tab), so the probe also runs there: a session that ended
 * comes back as the cloud's refusal, which the same interceptor turns into
 * the "remote session has ended" screen.
 */
function probeSession(): void {
  if (!hasSession() && !inRemoteSession()) return;
  fetch(`${BASE}/system/version`).catch(() => {
    /* server unreachable — not an answer about the session */
  });
}

/** A socket the server turned away because it is not ready for it yet, and
 *  said why: no session question, and a start is retried on a short steady
 *  wait rather than the growing one a dropped network gets. */
function retryWhenReady(close: SocketClose): void {
  const starting = close.reason === "starting";
  const wait = starting ? STARTING_RETRY_DELAY : reconnectDelay;
  if (!starting) reconnectDelay = Math.min(reconnectDelay * 1.5, MAX_RECONNECT_DELAY);
  console.log(`[WS] The server is ${close.reason || "not ready"}; trying again in ${wait / 1000}s...`);
  reconnectTimer = setTimeout(connect, wait);
}

/** A close the server meant, handled here; false for one that is handled as
 *  a drop.
 *
 *  NOT_READY_CLOSE: the server is not ready for us yet, and said why.
 *
 *  4001, auth rejection. The server closes an unauthenticated programmer
 *  socket with 4001 BEFORE accepting the upgrade (ws.py), so a browser never
 *  sees that code: it reports 1006 (abnormal close, no message), the same as
 *  a proxy that refuses the upgrade with 401. An explicit 4001 arrives only
 *  from a server that accepts first; it is unambiguous, so bounce to login
 *  immediately. The panel's own refusal, 4010, is accepted then closed so
 *  panel.js can read it; it never reaches this client, which connects as the
 *  programmer.
 *
 *  The cloud's code for a Remote Access session it ended (isEndedRemoteClose):
 *  the session is over, so say so and stop; no reconnect can bring it back. */
function handledClose(close: SocketClose): boolean {
  if (isEndedRemoteClose(close.code)) {
    endRemoteSession();
    return true;
  }
  if (close.code === NOT_READY_CLOSE) {
    retryWhenReady(close);
    return true;
  }
  if (close.code === 4001) {
    requestLogin(close.code);
    return true;
  }
  // The disconnect handlers have the close (useWebSocket says why).
  return close.code === ANOTHER_PAGE_CLOSE;
}

export function connect(): void {
  // A Remote Access session that ended does not come back on a retry: the
  // reconnect scheduled before the probe answered stops here.
  if (hasRemoteSessionEnded()) return;
  if (socket && socket.readyState <= WebSocket.OPEN) return;

  // Pass the session token as a Sec-WebSocket-Protocol subprotocol so the
  // server can authenticate the upgrade request — browsers can't attach
  // Authorization headers to WebSockets.
  const protocols = getAuthSubprotocols();
  socket = protocols
    ? new WebSocket(getWsUrl(), protocols)
    : new WebSocket(getWsUrl());

  // Connected once the server serves the socket, which it does with its
  // first message (the state snapshot), not when the handshake completes: a
  // socket the server is not ready for is accepted and closed at once
  // (NOT_READY_CLOSE), and must not read as connected in between.
  served = false;
  const serve = () => {
    served = true;
    console.log("[WS] Connected");
    everConnected = true;
    preOpenFailures = 0;
    reconnectDelay = 2000; // Reset backoff on successful connect
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    // Flush queued messages
    for (const queued of sendQueue) {
      try {
        socket!.send(JSON.stringify(queued));
      } catch {
        break;
      }
    }
    sendQueue = [];
    for (const handler of connectHandlers) {
      handler();
    }
  };

  socket.onmessage = (event) => {
    if (!served) serve();
    try {
      const msg = JSON.parse(event.data);
      // Respond to server heartbeat
      if (msg.type === "ping") {
        send({ type: "pong" });
        return;
      }
      for (const handler of handlers) {
        handler(msg);
      }
    } catch {
      console.warn("[WS] Failed to parse message", event.data);
    }
  };

  socket.onclose = (ev) => {
    if (ev.code === 4013) { window.location.reload(); return; }
    socket = null;
    served = false;
    const close: SocketClose = { code: ev.code, reason: ev.reason ?? "" };
    for (const handler of disconnectHandlers) {
      handler(close);
    }
    if (handledClose(close)) return;
    // A pre-open 1006 is ambiguous: it is equally the symptom of a refused
    // credential (see handledClose), a server still starting up or a
    // transient blip, so retry with backoff and only treat persistent
    // pre-open 1006s as an auth failure (otherwise a slow-starting server
    // wipes valid credentials).
    if (ev.code === 1006 && everConnected === false) {
      preOpenFailures += 1;
      if (preOpenFailures >= MAX_PREOPEN_RETRIES) {
        requestLogin(ev.code);
        return;
      }
    }
    // Once we have been connected there is no close code that tells us the
    // session died, so ask REST instead of retrying blind — see probeSession.
    if (everConnected) {
      probeSession();
    }
    if (hasRemoteSessionEnded()) return;
    console.log(`[WS] Disconnected (code ${ev.code}), reconnecting in ${reconnectDelay / 1000}s...`);
    reconnectTimer = setTimeout(connect, reconnectDelay);
    reconnectDelay = Math.min(reconnectDelay * 1.5, MAX_RECONNECT_DELAY);
  };

  socket.onerror = () => {
    socket?.close();
  };
}

/** Register a handler called each time the WebSocket opens (including reconnects). */
export function onConnect(handler: LifecycleHandler): () => void {
  connectHandlers.push(handler);
  return () => {
    connectHandlers = connectHandlers.filter((h) => h !== handler);
  };
}

/** Register a handler called each time the WebSocket closes, with how it
 *  closed. */
export function onDisconnect(handler: DisconnectHandler): () => void {
  disconnectHandlers.push(handler);
  return () => {
    disconnectHandlers = disconnectHandlers.filter((h) => h !== handler);
  };
}

export function disconnect(): void {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (socket) {
    // Detach handlers BEFORE closing so the imminent (async) onclose can't
    // reschedule a reconnect and resurrect the connection we just tore down —
    // or, on a logout-then-relogin, null out a freshly-created socket.
    socket.onopen = null;
    socket.onmessage = null;
    socket.onerror = null;
    socket.onclose = null;
    socket.close();
    socket = null;
  }
  served = false;
  // Reset per-session state so a later connect() starts fresh: a genuine auth
  // failure on the next first-open is detectable again (everConnected /
  // preOpenFailures), backoff is restored, and stale queued commands from this
  // session aren't replayed onto AV hardware (sendQueue).
  everConnected = false;
  preOpenFailures = 0;
  reconnectDelay = 2000;
  sendQueue = [];
}

export function onMessage(handler: MessageHandler): () => void {
  handlers.push(handler);
  return () => {
    handlers = handlers.filter((h) => h !== handler);
  };
}

/** Command types worth queuing during disconnect (stale state updates aren't). */
const QUEUEABLE_TYPES = new Set([
  "command", "macro.execute", "state.set",
]);

/** Send `msg` now; answers whether it left. One that did not is queued when
 *  its type is a command's, and dropped otherwise. */
export function send(msg: Record<string, unknown>): boolean {
  if (served && socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify(msg));
    return true;
  }
  if (typeof msg.type === "string" && QUEUEABLE_TYPES.has(msg.type)) {
    // Queue command-type messages for retry on reconnect
    if (sendQueue.length >= MAX_SEND_QUEUE) {
      sendQueue.shift(); // Drop oldest
    }
    sendQueue.push(msg);
  }
  return false;
}
