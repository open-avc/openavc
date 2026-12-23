/**
 * A counter that goes up each time what is failing in the scripts may have
 * changed: the server sent `script.errors.changed`, or the connection came
 * back after a gap in which it could have.
 *
 * Only a count, never a failure itself: the server's record
 * (`GET /api/scripts/errors`) is what the Scripts view shows, and the message
 * carries nothing. The count is what tells the view to ask again
 * (`useScriptErrorsRefresh`).
 */
import { create } from "zustand";

interface ScriptErrorsState {
  heard: number;
  /** Call when the server's record may have changed. */
  bump: () => void;
}

export const useScriptErrorsStore = create<ScriptErrorsState>((set) => ({
  heard: 0,
  bump: () => set((s) => ({ heard: s.heard + 1 })),
}));
