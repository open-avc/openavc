/**
 * A text field that is written when it is left, not as it is typed.
 *
 * The field shows a draft while somebody types in it. Leaving it (a click
 * away, Tab, Enter) hands the draft to `commit`; Escape leaves it with the
 * draft thrown away. While nobody is typing, the field follows `value`:
 * another element selected, an undo.
 *
 * `owner` is what the field is editing. A properties panel draws another
 * element's fields in place, the same input with a new `value` and `commit`,
 * and the canvas selects that element before the field it left is blurred: a
 * draft carried across would be written into the element arrived at. So a
 * new owner puts its own value in the field at once, and the blur that
 * follows writes nothing (NumericInput's `owner` is the same rule).
 */
import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, KeyboardEvent } from "react";

/** Enter and Escape both leave the field, whose blur commits; Escape first
 *  calls `cancel`, so the blur throws the typed text away. */
function leaveOnEnterOrEscape(e: KeyboardEvent<HTMLInputElement>, cancel: () => void) {
  if (e.key !== "Enter" && e.key !== "Escape") return;
  e.preventDefault();
  if (e.key === "Escape") cancel();
  (e.target as HTMLInputElement).blur();
}

export function useDraftText(value: string, owner: string, commit: (draft: string) => void) {
  const [draft, setDraft] = useState(value);
  const [focused, setFocused] = useState(false);
  // Set by Escape just before it blurs: the blur's commit reads the draft
  // from before the reset, so it is told to throw that draft away instead.
  const cancelled = useRef(false);
  // Compared during render, so the new owner's value is in the field before
  // any blur can read the draft out.
  const editing = useRef(owner);
  if (editing.current !== owner) {
    editing.current = owner;
    if (draft !== value) setDraft(value);
  }

  useEffect(() => {
    if (!focused) setDraft(value);
  }, [value, focused]);

  const inputProps = {
    value: draft,
    onChange: (e: ChangeEvent<HTMLInputElement>) => setDraft(e.target.value),
    onFocus: () => {
      cancelled.current = false;
      setFocused(true);
    },
    onBlur: () => {
      setFocused(false);
      if (cancelled.current) {
        cancelled.current = false;
        return;
      }
      commit(draft);
    },
    onKeyDown: (e: KeyboardEvent<HTMLInputElement>) =>
      leaveOnEnterOrEscape(e, () => {
        cancelled.current = true;
        setDraft(value);
      }),
  };
  return { draft, setDraft, inputProps };
}
