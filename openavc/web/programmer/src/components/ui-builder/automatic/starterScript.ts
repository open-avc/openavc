/**
 * Put a behavior's example script in the project, through the same door as
 * Scripts > New, then the variable it fills. The script goes first: where the
 * system does not allow one to be created, the project is left as it was. What
 * is unsaved is saved before it, because creating a script reads the project
 * back from the server.
 */
import * as api from "../../../api/restClient";
import { useProjectStore } from "../../../store/projectStore";
import { saveNow } from "../../../store/saveState";
import type { Behavior } from "./behaviors";

type StarterScript = NonNullable<Behavior["script"]>;

/** Add the variable a script fills, unless the project has one by that id. */
async function addVariable({ id, label }: StarterScript["variable"]): Promise<void> {
  const { project, update } = useProjectStore.getState();
  if (!project || project.variables.some((variable) => variable.id === id)) return;
  update({ variables: [...project.variables, { id, type: "string", default: "", label }] });
  if (!(await saveNow())) {
    throw new Error(`The script was created, but its variable, ${label}, was not saved. Save the project to keep it.`);
  }
}

export async function addStarterScript(script: StarterScript): Promise<void> {
  if (!useProjectStore.getState().project) throw new Error("No project is open.");
  if (!(await saveNow())) throw new Error("The project could not be saved, so the script was not created. Save it and try again.");
  await api.createScript({ id: script.id, file: `${script.id}.py`, description: script.description, source: script.source });
  await useProjectStore.getState().load();
  await addVariable(script.variable);
}
