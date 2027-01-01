import { besideNamesOf } from "../../api/liveNames";
import { resolveProjectMatrices } from "../../api/matrixPreview";
import { everyElement, withElements } from "../../api/projectElements";
import type { ProjectConfig } from "../../api/types";
import { besideNames, liveNameKeys } from "./liveName";

/**
 * The project on screen as a panel is sent it, for a frame that draws it before
 * it is saved: each matrix's rows written out, and beside each live name what
 * the platform says of it. Where the platform cannot be asked, the project
 * goes as it is.
 */
export async function projectForPanel(project: ProjectConfig): Promise<ProjectConfig> {
  const keys = everyElement(project).flatMap(liveNameKeys);
  const [resolved, names] = await Promise.all([
    resolveProjectMatrices(project), keys.length > 0 ? besideNamesOf(project, keys) : null,
  ]);
  return names ? withElements(resolved, (el) => besideNames(el, (key) => names.get(key))) : resolved;
}
