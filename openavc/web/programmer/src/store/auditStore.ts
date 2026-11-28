/**
 * Device audit store: whether the wizard is open, which step it shows, and
 * the running session as the server last described it.
 *
 * The session is replaced wholesale on every `audit.state` and patched per
 * activity on `audit.progress` (see applyAuditMessage), so a component that
 * selects `session` re-renders only when it changed. Select primitives or the
 * stored objects themselves; never build an object inside a selector.
 */
import { create } from "zustand";
import type { AuditSessionState, AuditTimelineEntry, AuditTrafficEntry } from "../api/auditClient";
import {
  appendTraffic,
  applyAuditMessage,
  isStaleReply,
  messageSeq,
  type AuditStep,
} from "../views/devices/audit/auditHelpers";

// The audit this tab's wizard follows. Kept in the tab's session storage, so
// a reload reopens the wizard on it: a page that closes cancels the audit
// unless a page follows it again a moment later.
const FOLLOWING_KEY = "openavc.audit.following";

export function rememberFollowedAudit(sessionId: string | null): void {
  try {
    if (sessionId) sessionStorage.setItem(FOLLOWING_KEY, sessionId);
    else sessionStorage.removeItem(FOLLOWING_KEY);
  } catch {
    /* storage blocked: a reload then ends the audit, as a closed page does */
  }
}

export function followedAudit(): string | null {
  try {
    return sessionStorage.getItem(FOLLOWING_KEY);
  } catch {
    return null;
  }
}

interface AuditStoreState {
  open: boolean;
  /** The address an entry point filled in (a Discovery result, say). */
  presetAddress: string;
  /** The project device whose page opened the wizard ("" otherwise). */
  presetDevice: string;
  /** The problem report sent just before, when its Sent screen opened the
   *  wizard (Run a Device Audit); the audit's report names it. */
  presetFollows: { report_id: string; reference: string } | null;
  step: AuditStep;
  session: AuditSessionState | null;
  timeline: AuditTimelineEntry[];
  /** The driver's traffic as it arrives (the newest few hundred entries). */
  traffic: AuditTrafficEntry[];
  /** The newest message number applied for this session: a reply older than
   *  it is not applied (see isStaleReply). */
  seq: number;
  /** Why the server refused to start the network check, in its words ("" when
   *  it started or has not been asked): the network step shows it beside its
   *  Start button (see startCheck). */
  checkRefusal: string;

  openWizard: (opts?: {
    address?: string;
    deviceId?: string;
    followsReport?: { report_id: string; reference: string };
  }) => void;
  closeWizard: () => void;
  setStep: (step: AuditStep) => void;
  setSession: (session: AuditSessionState | null) => void;
  setCheckRefusal: (text: string) => void;
  applyMessage: (msg: Record<string, unknown>) => void;
}

export const useAuditStore = create<AuditStoreState>((set) => ({
  open: false,
  presetAddress: "",
  presetDevice: "",
  presetFollows: null,
  step: "target",
  session: null,
  timeline: [],
  traffic: [],
  seq: 0,
  checkRefusal: "",

  openWizard: (opts) =>
    set({
      open: true,
      presetAddress: opts?.address ?? "",
      presetDevice: opts?.deviceId ?? "",
      presetFollows: opts?.followsReport ?? null,
      step: "target",
      timeline: [],
      traffic: [],
      seq: 0,
      checkRefusal: "",
    }),
  closeWizard: () => {
    rememberFollowedAudit(null);
    set({
      open: false, session: null, timeline: [], traffic: [], step: "target", seq: 0,
      presetFollows: null, checkRefusal: "",
    });
  },
  setStep: (step) => set({ step }),
  setCheckRefusal: (checkRefusal) => set({ checkRefusal }),
  setSession: (session) =>
    set((state) => {
      if (isStaleReply(state.session, state.seq, session)) return state;
      const same = !!session && session.session_id === state.session?.session_id;
      return { session, seq: Math.max(same ? state.seq : 0, session?.seq ?? 0) };
    }),
  applyMessage: (msg) =>
    set((state) => {
      const mine = !!state.session && msg.session_id === state.session.session_id;
      const seq = mine ? Math.max(state.seq, messageSeq(msg) ?? 0) : state.seq;
      if (msg.type === "audit.traffic") {
        const traffic = appendTraffic(state.traffic, msg, state.session?.session_id ?? null);
        if (traffic === state.traffic) return seq === state.seq ? state : { seq };
        return { traffic, seq };
      }
      const next = applyAuditMessage(state.session, state.timeline, msg);
      if (next.session === state.session && next.timeline === state.timeline) {
        return seq === state.seq ? state : { seq };
      }
      return { session: next.session, timeline: next.timeline, seq };
    }),
}));
