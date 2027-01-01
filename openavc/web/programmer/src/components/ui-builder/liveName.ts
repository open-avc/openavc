/**
 * Where a control keeps its live name, the name its device has for something
 * shown in place of its own words: `bindings.show.label`, and for one choice of
 * a Dropdown or one typed row of a List the row's `label_key`. What counts as a
 * name is the platform's (openavc/ui/live_names.py) and the panel's
 * (web/panel/modules/live_name.js).
 */
import type { UIElement, UIElementOption } from "../../api/types";

/** A control, as far as its live names go. */
type Named = Pick<UIElement, "bindings" | "options" | "items">;

/** The state key a control's live name is read from, "" for one without. */
export function liveNameKey({ bindings }: Pick<UIElement, "bindings">): string {
  const key = (bindings as { show?: { label?: { key?: unknown } } } | undefined)?.show?.label?.key;
  return typeof key === "string" ? key : "";
}

/** The lists a control has of its own, whose rows can each have a live name. */
const ROWS = ["options", "items"] as const;

/** The state key of each row that has a live name, with the list it is in.
 *  Mirrors `named_rows` in openavc/ui/live_names.py. */
export function namedRows(el: Named): [(typeof ROWS)[number], string][] {
  return ROWS.flatMap((list) => (Array.isArray(el[list]) ? el[list] : [])
    .filter((row) => typeof row?.label_key === "string" && row.label_key)
    .map((row): [(typeof ROWS)[number], string] => [list, row.label_key!]));
}

/** Every live name a control has, by its key. */
export function liveNameKeys(el: Named): string[] {
  return [liveNameKey(el), ...namedRows(el).map(([, key]) => key)].filter(Boolean);
}

/** A row with a live name, or with none for an empty key. */
export function withRowName(row: UIElementOption, key: string): UIElementOption {
  const { label_key: _was, ...plain } = row;
  return key ? { ...plain, label_key: key } : plain;
}

/** The control with something put beside each of its live names' keys, as the
 *  panel is sent it; the control itself when it has none. */
export function besideNames<E extends UIElement>(el: E, beside: (key: string) => object | undefined): E {
  if (liveNameKeys(el).length === 0) return el;
  const next = { ...el };
  const own = liveNameKey(el);
  if (own) {
    const bindings = el.bindings as { show: { label: object } };
    next.bindings = {
      ...bindings, show: { ...bindings.show, label: { ...bindings.show.label, ...beside(own) } },
    } as unknown as UIElement["bindings"];
  }
  for (const list of ROWS) {
    if (Array.isArray(el[list])) {
      next[list] = el[list].map((row) => (row?.label_key ? { ...row, ...beside(row.label_key) } : row));
    }
  }
  return next;
}
