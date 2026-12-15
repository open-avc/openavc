/**
 * Which panels a Go to Page or a Show Sub-page moves, on a control's action and
 * as a macro step: the Programmer's half of the server's rule
 * (`openavc/core/panel_reach.py`).
 *
 * `panels` is `all` (also when it is absent, which is how a move made before
 * the choice is stored), `pressed` (the panel whose control was pressed, or
 * that started the macro) or `named` (the panels in `panel_names`, by the name
 * each was approved under on the Dashboard's Panels list; `OWN_SCREEN` is the
 * system's own screen). A stored name matches an approved panel's as
 * `sameName` says, the server's `same_name`.
 */

export type PanelTarget = "all" | "pressed" | "named";

/** The entry `panel_names` holds for the system's own screen. */
export const OWN_SCREEN = "$own_screen";
export const OWN_SCREEN_LABEL = "This system's own screen";

export const PANEL_TARGET_CHOICES: readonly { value: PanelTarget; label: string }[] = [
  { value: "all", label: "All panels" },
  { value: "pressed", label: "The panel that was pressed" },
  { value: "named", label: "Panels by name" },
];

/** The two fields, as a step or an action holds them. */
export interface PanelChoice {
  panels?: string;
  panel_names?: string[];
}

export function targetOf(holder: PanelChoice | null | undefined): PanelTarget {
  const word = holder?.panels;
  return word === "pressed" || word === "named" ? word : "all";
}

export function namesOf(holder: PanelChoice | null | undefined): string[] {
  const names = holder?.panel_names;
  return Array.isArray(names) ? names.filter((name): name is string => typeof name === "string") : [];
}

/** The two fields alone, to carry over when the rest of an action is replaced. */
export function panelChoice(holder: PanelChoice | null | undefined): PanelChoice {
  const target = targetOf(holder);
  if (target === "all") return {};
  return target === "named" ? { panels: target, panel_names: namesOf(holder) } : { panels: target };
}

/** The fields for a new choice: none for every panel, which is what a move
 *  without them does; the names kept for "named". */
export function choosing(holder: PanelChoice | null | undefined, target: PanelTarget): PanelChoice {
  if (target === "all") return { panels: undefined, panel_names: undefined };
  if (target === "pressed") return { panels: target, panel_names: undefined };
  return { panels: target, panel_names: namesOf(holder) };
}

export function sameName(a: string, b: string): boolean {
  return a.trim().toLowerCase() === b.trim().toLowerCase();
}

/** The names a step holds that no approved panel has, the own screen aside. */
export function unknownNames(names: readonly string[], approved: readonly string[]): string[] {
  return names.filter((name) => name !== OWN_SCREEN && !approved.some((known) => sameName(known, name)));
}

/** A held name as the Programmer shows it. */
export function nameLabel(name: string): string {
  return name === OWN_SCREEN ? OWN_SCREEN_LABEL : name;
}

/** The names an approved panel list offers, each once, in its order. */
export function approvedNames(approved: readonly { name: string }[]): string[] {
  const names: string[] = [];
  for (const { name } of approved) {
    if (name.trim() && !names.some((known) => sameName(known, name))) names.push(name);
  }
  return names;
}

/** What a step's or a control's summary adds about its panels: nothing for
 *  every one. */
export function reachSummary(holder: PanelChoice | null | undefined): string {
  const target = targetOf(holder);
  if (target === "pressed") return "the panel that was pressed";
  if (target === "named") {
    const names = namesOf(holder);
    return names.length ? names.map(nameLabel).join(", ") : "no panel chosen";
  }
  return "";
}
