/**
 * The design canvas, kept on the values the devices report.
 *
 * The canvas is the panel in a frame with no socket of its own, so the Builder
 * hands it the values: all of them with each definition (`allValues`), and from
 * then on what moved (`openavc:editor-state`), which the panel draws through
 * the same door a panel in a space does, on the controls that read it alone.
 *
 * The store is listened to, never read as a hook: some values move many times a
 * second, and drawing the whole canvas component for each would make the page
 * heavy to work on. What moved between two frames goes as one message.
 */
import { useCallback, useEffect, useRef, type RefObject } from "react";
import { useConnectionStore } from "../../store/connectionStore";

type Values = Record<string, unknown>;

/** What turns `before` into `now`: the values that differ and the keys that went away, or null when none did. */
export function whatMoved(before: Values, now: Values): { changes: Values; gone: string[] } | null {
  const changed = Object.entries(now).filter(([key, value]) => before[key] !== value || !(key in before));
  const gone = Object.keys(before).filter((key) => !(key in now));
  return changed.length || gone.length ? { changes: Object.fromEntries(changed), gone } : null;
}

/**
 * Tell `frame` what moves while `designing`. Returns `allValues`, which every
 * definition sent to the frame carries: what moves is told from there on.
 */
export function useLiveCanvas(frame: RefObject<HTMLIFrameElement | null>, designing: boolean): () => Values {
  const told = useRef<Values | null>(null);
  const allValues = useCallback(() => {
    const values = useConnectionStore.getState().liveState;
    told.current = values;
    return values;
  }, []);

  useEffect(() => {
    if (!designing) return;
    let next: number | null = null;
    const tell = () => {
      next = null;
      const before = told.current;
      // No definition has gone over yet; the first one brings every value.
      if (!before) return;
      const moved = whatMoved(before, allValues());
      if (!moved) return;
      frame.current?.contentWindow?.postMessage({ type: "openavc:editor-state", ...moved }, window.location.origin);
    };
    const stop = useConnectionStore.subscribe((now, was) => {
      if (now.liveState !== was.liveState) next ??= requestAnimationFrame(tell);
    });
    return () => {
      stop();
      if (next !== null) cancelAnimationFrame(next);
    };
  }, [frame, designing, allValues]);

  return allValues;
}
