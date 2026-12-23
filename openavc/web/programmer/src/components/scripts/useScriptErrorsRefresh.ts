// When the Scripts view asks the server again for what is failing in its
// scripts (`GET /api/scripts/errors`), while it is open.
import { useEffect, useRef } from "react";
import { useScriptErrorsStore } from "../../store/scriptErrorsStore";

/** How long a change waits for the others that come with it. */
export const REASK_AFTER_MS = 250;

/**
 * Re-ask the record when the server says it changed while the view is open
 * (`script.errors.changed`: a script failed while running, did not load, was
 * given up on, or was reloaded, by whatever door).
 *
 * A timer failing every tick changes it every tick, so the changes in a
 * window become one ask at its end: at most one a window, and always one
 * after the last change. What was heard before the view opened asks nothing;
 * the view asks for the record itself on opening.
 */
export function useScriptErrorsRefresh(refresh: () => void): void {
  const heard = useScriptErrorsStore((s) => s.heard);

  const latest = useRef(refresh);
  latest.current = refresh;
  const seen = useRef(heard);
  const pending = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (heard === seen.current) return;
    seen.current = heard;
    if (pending.current !== null) return;
    pending.current = setTimeout(() => {
      pending.current = null;
      latest.current();
    }, REASK_AFTER_MS);
  }, [heard]);

  useEffect(() => () => {
    if (pending.current !== null) clearTimeout(pending.current);
    pending.current = null;
  }, []);
}
