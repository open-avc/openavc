/**
 * The UI Builder's undo history after a change somebody else made: dropped
 * when undoing would write over that change, and said, so Ctrl+Z doing nothing
 * is no surprise.
 */
import type { ProjectConfig } from "../api/types";
import { useProjectStore } from "./projectStore";
import { showInfo } from "./toastStore";
import { useUIBuilderStore } from "./uiBuilderStore";

const CHANGED_ELSEWHERE = "Project modified externally. Undo history was cleared, so Ctrl+Z starts from here";

/** `before` is the project held until now, and `changed` the sections the
 *  server named; without them the two projects are compared. */
export function dropStaleHistory(before: ProjectConfig | null, changed?: readonly string[] | null, said = CHANGED_ELSEWHERE) {
  const after = useProjectStore.getState().project;
  if (useUIBuilderStore.getState().clearUndoHistoryIfStale(before, after, changed)) {
    showInfo(said);
  }
}
