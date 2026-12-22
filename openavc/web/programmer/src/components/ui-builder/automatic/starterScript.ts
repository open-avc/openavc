/**
 * Put a behavior's example script in the project: the variable it fills, then
 * the script, through the same door as Scripts > New. What is unsaved is saved
 * first, because creating a script reads the project back from the server.
 */
import * as api from "../../../api/restClient";
import { useProjectStore } from "../../../store/projectStore";
import { saveNow } from "../../../store/saveState";
import type { Behavior } from "./behaviors";

export async function addStarterScript(script: NonNullable<Behavior["script"]>): Promise<void> {
  const { project, update } = useProjectStore.getState();
  if (!project) throw new Error("No project is open.");
  const { id, label } = script.variable;
  if (!project.variables.some((variable) => variable.id === id)) {
    update({ variables: [...project.variables, { id, type: "string", default: "", label }] });
  }
  if (!(await saveNow())) throw new Error("The project could not be saved, so the script was not created. Save it and try again.");
  await api.createScript({ id: script.id, file: `${script.id}.py`, description: script.description, source: script.source });
  await useProjectStore.getState().load();
}
