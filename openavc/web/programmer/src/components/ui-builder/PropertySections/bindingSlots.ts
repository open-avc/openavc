/**
 * Writing one slot of an element's `show` bindings from the Basic section,
 * where a field stands for a binding (a countdown's state key, a button's
 * state colours). The Bindings tab writes both halves in BindingProperties.
 */
import type { UIElement } from "../../../api/types";

/** The element's bindings with one `show` slot written, or dropped when
 *  `binding` is undefined, and `show` with it once it holds nothing. */
export function withShowSlot(
  element: UIElement,
  slot: string,
  binding: Record<string, unknown> | undefined,
): Record<string, unknown> {
  const bindings: Record<string, unknown> = { ...element.bindings };
  const show = { ...(bindings.show as Record<string, unknown> | undefined) };
  if (binding) show[slot] = binding;
  else delete show[slot];
  if (Object.keys(show).length > 0) bindings.show = show;
  else delete bindings.show;
  return bindings;
}
