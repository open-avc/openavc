/** What of a project is a collection that is open to be changed: which ones
 *  are, what belongs to each, and which one a page, a macro or a script is of. */
import type { OpenParts, PartKind } from "../api/collectionsClient";
import type { ProjectConfig } from "../api/types";

type InProject = NonNullable<ProjectConfig["added_collections"]>[number];
/** One that is open, with everything that belongs to it, by kind and id. */
export type OpenEdit = InProject & { editing: NonNullable<InProject["editing"]> };

function isOpen(one: InProject): one is OpenEdit {
  return !!one.editing;
}

/** Every one that is open in a project. `open` is what the server says belongs to each. */
export function openEdits(held: ProjectConfig | null, open: OpenParts[]): OpenEdit[] {
  return (held?.added_collections ?? []).filter(isOpen).map((one) => {
    const now = open.find(({ id }) => id === one.id)?.parts ?? {};
    const made = Object.entries(now).map(([kind, ids]) => [kind, { ...Object.fromEntries(ids.map((id) => [id, ""])), ...one.parts[kind] }]);
    return { ...one, parts: { ...one.parts, ...Object.fromEntries(made) } };
  });
}

/** The devices and child entities one is on here, by name, as the server says. */
export const usesOf = (edit: OpenEdit, open: OpenParts[]): string[] => open.find(({ id }) => id === edit.id)?.uses ?? [];

/** The devices one uses that this project does not have, as the server says. */
export const lackedBy = (edit: OpenEdit, open: OpenParts[]): string[] => open.find(({ id }) => id === edit.id)?.lacks ?? [];

/** The one a collection is open as. */
export function editOf(held: ProjectConfig | null, collection: string): OpenEdit | undefined {
  return openEdits(held, []).find(({ editing }) => editing.id === collection);
}

/** The one of those that are open that a page, a macro or a script belongs to. */
export function editWith(open: OpenEdit[], kind: PartKind, id: string | null | undefined): OpenEdit | undefined {
  return id ? open.find((one) => id in (one.parts[kind] ?? {})) : undefined;
}

/** Whether its controls went with the page they were on, so that there is nothing to save. */
export function isPageGone({ editing, parts }: OpenEdit, held: ProjectConfig | null): boolean {
  const here = new Set(held?.ui.pages.map((page) => page.id));
  const others = editing.page in (editing.names?.page ?? {}) ? Object.keys(parts.page ?? {}) : [];
  return Object.keys(editing.names?.control ?? {}).length > 0 && ![editing.page, ...others].some((page) => here.has(page));
}

/** A page, a macro or a script of one that is open. */
export interface PartOfEdit {
  kind: "page" | "macro" | "script";
  id: string;
  called: string;
}

/** What there is of it to change, but for a page with nothing on it. */
export function partsOf({ parts }: OpenEdit, held: ProjectConfig | null): PartOfEdit[] {
  const has = (kind: PartKind) => ({ id }: { id: string }) => id in (parts[kind] ?? {});
  const pages = held?.ui.pages.filter((page) => page.elements.length > 0).filter(has("page")) ?? [];
  return [
    ...pages.map(({ id, name }): PartOfEdit => ({ kind: "page", id, called: name })),
    ...(held?.macros.filter(has("macro")) ?? []).map(({ id, name }): PartOfEdit => ({ kind: "macro", id, called: name })),
    ...(held?.scripts.filter(has("script")) ?? []).map(({ id, file }): PartOfEdit => ({ kind: "script", id, called: file })),
  ];
}
