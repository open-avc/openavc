/**
 * What a delete of a control, a master or a page in the UI Builder says afterwards:
 * the places the project still names each control it took (a control, a
 * master, a macro's steps, a trigger, a variable: `controlReferences`, the
 * rename's own walk) and the scripts whose source reads, writes or watches
 * one of its `ui.<id>.` keys. The delete itself is never held up: the words
 * come once it is made, in a warning that stays until it is dismissed, since
 * each place is something to go and update. Nothing is said when nothing
 * names a deleted control. The AI's delete answers with the same places
 * (openavc/ui/control_references.py).
 */
import { getScriptReferences } from "../../api/stateClient";
import type { ProjectConfig, ScriptReference, UIPage } from "../../api/types";
import { controlReferences, type ControlReference } from "./projectRewrites";
import { takenElementIds } from "./takenElementIds";
import { showLastingWarning } from "../../store/toastStore";

function nameOf(holders: { id: string; name?: string }[], id: string): string {
  return holders.find((h) => h.id === id)?.name || id;
}

/** One place, in the words the IDE shows for it. */
function placeWords(ref: ControlReference, project: ProjectConfig): string {
  const macroName = (id: string) => nameOf(project.macros || [], id);
  switch (ref.kind) {
    case "binding":
      return ref.page_id === undefined
        ? `master "${ref.element_id}"`
        : `control "${ref.element_id}" on page "${nameOf(project.ui.pages, ref.page_id)}"`;
    case "macro":
      return `macro "${macroName(ref.macro_id)}"`;
    case "trigger":
      return `trigger "${ref.trigger_id}" in macro "${macroName(ref.macro_id)}"`;
    case "variable":
      return `variable "${ref.variable_id}"`;
  }
}

/** Each script that names one of the control's keys, once. */
function scriptWords(scriptRefs: ScriptReference[], id: string): string[] {
  const prefix = `ui.${id}.`;
  const files = scriptRefs.filter((r) => r.key.startsWith(prefix)).map((r) => r.script_name);
  return [...new Set(files)].map((file) => `script "${file}"`);
}

function listed(words: string[]): string {
  return words.length === 1 ? words[0] : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

/** The words for what `project`, as the delete left it, still names each of
 *  `ids` from, with the script lines `scriptRefs` read; null when nothing
 *  names any of them. A control of that id still in the project is named by
 *  what names it, so it is left out. */
export function stillNamedWords(project: ProjectConfig, ids: string[], scriptRefs: ScriptReference[]): string | null {
  const { pages, master_elements = [] } = project.ui;
  const holders = { pages, master_elements, macros: project.macros || [], variables: project.variables || [] };
  const taken = takenElementIds(pages, master_elements.map((m) => m.id));
  const sentences = ids.filter((id) => !taken.has(id)).flatMap((id) => {
    const places = [
      ...controlReferences(holders, id).map((ref) => placeWords(ref, project)),
      ...scriptWords(scriptRefs, id),
    ];
    return places.length ? [`"${id}" is still named by ${listed(places)}.`] : [];
  });
  return sentences.length ? `${sentences.join(" ")} Update or remove them, or undo the delete.` : null;
}

/** Say what `project`, as a delete of `ids` left it, still names them from.
 *  With scripts in the project their key references are read first; when
 *  that fails, what the project holds is still said. */
export function sayWhatStillNames(project: ProjectConfig, ids: string[]): void {
  const say = (scriptRefs: ScriptReference[]) => {
    const words = stillNamedWords(project, ids, scriptRefs);
    if (words) showLastingWarning(words);
  };
  if ((project.scripts || []).length === 0) {
    say([]);
    return;
  }
  getScriptReferences().then(say, () => say([]));
}

/** Say what still names the controls a page delete took: `project` as it was,
 *  the page deleted, and what the delete changed (`patch`). */
export function sayWhatAPageDeleteLeft(
  project: ProjectConfig | null,
  page: UIPage | undefined,
  patch: Partial<ProjectConfig>,
): void {
  if (!project || !page) return;
  sayWhatStillNames({ ...project, ...patch }, page.elements.map((el) => el.id));
}
