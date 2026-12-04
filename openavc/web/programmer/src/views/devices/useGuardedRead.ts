/**
 * A device page editor's read of its rows from the server, held against the
 * person's edits. A read that resolves after an edit made since it began is
 * dropped, so it never replaces what was typed meanwhile (a reload when the
 * project arrives, or the read-back after a save). `loading` is true while a
 * read is out: an editor holds its add buttons until its rows have landed,
 * since a row added to an empty list before then would be saved in place of
 * the device's own.
 */
import { useCallback, useRef, useState } from "react";

export type GuardedRead = {
  /** Call on every edit. */
  edited: () => void;
  /** The edits so far, for a read that should be judged from an earlier
   *  moment than its own start (a save's read-back, from the save). */
  editsNow: () => number;
  /** Fetch, then apply what came back unless an edit was made since
   *  `since` (default: now); true when it was applied. */
  read: <T>(fetch: () => Promise<T>, apply: (value: T) => void, since?: number) => Promise<boolean>;
  loading: boolean;
};

export function useGuardedRead(): GuardedRead {
  const edits = useRef(0);
  const [loading, setLoading] = useState(false);
  const edited = useCallback(() => {
    edits.current += 1;
  }, []);
  const editsNow = useCallback(() => edits.current, []);
  const read = useCallback(
    async <T,>(fetch: () => Promise<T>, apply: (value: T) => void, since?: number) => {
      const from = since ?? edits.current;
      setLoading(true);
      try {
        const value = await fetch();
        const unchanged = edits.current === from;
        if (unchanged) apply(value);
        return unchanged;
      } finally {
        setLoading(false);
      }
    },
    [],
  );
  return { edited, editsNow, read, loading };
}
