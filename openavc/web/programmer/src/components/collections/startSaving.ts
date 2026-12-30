/** Opening Save as collection on what is picked, wherever it is picked: controls
 *  or a page in the UI Builder, a macro, a script. */
import type { MacroConfig, ScriptConfig, UIPage } from "../../api/types";
import { useCollectionsStore } from "../../store/collectionsStore";

const start = () => useCollectionsStore.getState().startSaving;

export function saveControls(page: UIPage, ids: string[]): void {
  const only = ids.length === 1 ? page.elements.find((element) => element.id === ids[0]) : undefined;
  start()({ page: page.id, controls: ids }, only?.label || only?.text || "");
}

export function savePage(page: UIPage): void {
  start()({ page: page.id }, page.name);
}

export function saveMacro(macro: MacroConfig): void {
  start()({ macros: [macro.id] }, macro.name);
}

export function saveScript(script: ScriptConfig): void {
  start()({ scripts: [script.id] }, script.description || script.id);
}
