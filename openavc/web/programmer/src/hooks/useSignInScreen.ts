/**
 * useSignInScreen -- which screen the Programmer opens on (first-run setup,
 * sign-in, or the app), and what sends an open one back to sign-in: a refused
 * request, a password reset on the system, a Remote Access session that ended.
 */
import { useCallback, useEffect, useState } from "react";
import {
  AUTH_REQUIRED_EVENT,
  REMOTE_SESSION_ENDED_EVENT,
  type AuthProbe,
  type AuthRequiredDetail,
  hasSession,
  probeAuth,
} from "../api/auth";
import { useDriverBuilderStore } from "../store/driverBuilderStore";
import { useProjectStore } from "../store/projectStore";

type AuthState = "checking" | "setup" | "needed" | "ready" | "remote_ended" | "not_its_name";

/** Why the sign-in screen came up over an open Programmer; null when it is the
 *  first screen the tab showed. */
type SignInReason = "ended" | "now_required" | null;

/** The screen each answer to the auth probe opens on. */
const PROBE_SCREEN: Record<AuthProbe["state"], AuthState> = {
  setup: "setup",
  required: "needed",
  not_its_name: "not_its_name",
  ok: "ready",
  error: "ready",
};

/** Whether this tab holds edits nobody has saved. */
function hasUnsavedWork(): boolean {
  return useProjectStore.getState().dirty || useDriverBuilderStore.getState().dirty;
}

/** Why a refused request brought the sign-in screen up. A tab that never
 *  signed in had no session to end: the instance has just started requiring a
 *  password. Requests in flight together are refused together, and the first
 *  refusal drops the session, so a later one says nothing about why. */
function reasonFor(known: SignInReason, detail?: AuthRequiredDetail): SignInReason {
  if (known === "ended" || detail?.hadSession !== false) return "ended";
  return "now_required";
}

export function useSignInScreen() {
  const [authState, setAuthState] = useState<AuthState>(() =>
    hasSession() ? "ready" : "checking",
  );
  // Why the sign-in screen is showing, and whether the user had edits in
  // flight when it appeared. Captured at the 401 rather than read at render,
  // so it describes the moment the session ended.
  const [signInReason, setSignInReason] = useState<SignInReason>(null);
  const [unsavedWork, setUnsavedWork] = useState(false);
  // Where to open the Programmer instead, when this page was opened at a name
  // the system does not answer to (the server's sentence).
  const [notItsName, setNotItsName] = useState("");

  // On first mount with no cached session, ask the server which screen to show:
  // a first-run setup (unclaimed shipped instance), the login screen (a
  // credential is set), or straight into the app (dev / anonymous allowed).
  useEffect(() => {
    if (authState !== "checking") return;
    let cancelled = false;
    probeAuth().then(({ state, message }) => {
      if (cancelled) return;
      setNotItsName(message ?? "");
      setAuthState(PROBE_SCREEN[state]);
    });
    return () => {
      cancelled = true;
    };
  }, [authState]);

  // A password reset on the system leaves nothing to sign in with: the server
  // refuses this tab's session and every password, and is waiting for a new
  // one to be set up.
  const openSetupIfNoPassword = useCallback(async () => {
    const { state } = await probeAuth();
    if (state === "setup") setAuthState((shown) => (shown === "needed" ? "setup" : shown));
  }, []);

  useEffect(() => {
    if (authState === "needed") void openSetupIfNoPassword();
  }, [authState, openSetupIfNoPassword]);

  // Drop back to the login screen if any /api request comes back 401. The
  // usual cause is a restart, which ends every session in memory, and the
  // usual first casualty is the autosave carrying the user's work — so the
  // sign-in screen says the work is still here rather than leaving them to
  // guess.
  useEffect(() => {
    const handler = (e: Event) => {
      setUnsavedWork(hasUnsavedWork());
      const { detail } = e as CustomEvent<AuthRequiredDetail | undefined>;
      setSignInReason((known) => reasonFor(known, detail));
      // A late refusal leaves a setup form somebody is filling in alone.
      setAuthState((shown) => (shown === "setup" ? shown : "needed"));
    };
    window.addEventListener(AUTH_REQUIRED_EVENT, handler);
    return () => window.removeEventListener(AUTH_REQUIRED_EVENT, handler);
  }, []);

  // The Remote Access session this tab came through is gone. Nothing in the
  // tab can reach the system any more, and its password would not help.
  useEffect(() => {
    const handler = () => {
      setUnsavedWork(hasUnsavedWork());
      setAuthState("remote_ended");
    };
    window.addEventListener(REMOTE_SESSION_ENDED_EVENT, handler);
    return () => window.removeEventListener(REMOTE_SESSION_ENDED_EVENT, handler);
  }, []);

  const openApp = () => {
    setSignInReason(null);
    setUnsavedWork(false);
    setAuthState("ready");
  };

  return { authState, signInReason, unsavedWork, notItsName, openApp, openSetupIfNoPassword };
}
