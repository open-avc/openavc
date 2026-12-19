/**
 * Delete Unused, the Variables header's button: every variable nothing reads
 * (`buildUsageMap`: the project's parts as they stand on screen, the scripts,
 * and the plugins' saved settings, read as the button is pressed), asked about
 * by name, then deleted as one undo step with the monitors watching them.
 * When the plugin settings cannot be read, nothing is offered: a variable only
 * a plugin reads would count as unused.
 */
import { useEffect, type ReactNode } from "react";
import { dropMonitorsForVariable } from "../../api/monitorHelpers";
import { pluginReferences } from "../../api/pluginReferences";
import type { ScriptReference, VariableConfig } from "../../api/types";
import { useProjectStore } from "../../store/projectStore";
import { buildUsageMap, codeStyle } from "./variablesShared";

/** The question the Variables view shows. */
export interface PendingConfirm {
  title: string;
  message: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
}

/** Listens for the header button, for as long as the view is open. `ask`
 *  shows a question (null closes it); `onDeleted` is told the ids deleted. */
export function useDeleteUnused(
  scriptRefs: ScriptReference[],
  ask: (question: PendingConfirm | null) => void,
  onDeleted: (ids: Set<string>) => void,
): void {
  useEffect(() => {
    const handler = async () => ask(await deleteUnusedQuestion(scriptRefs, ask, onDeleted));
    window.addEventListener("openavc:delete-unused-vars", handler);
    return () => window.removeEventListener("openavc:delete-unused-vars", handler);
  }, [scriptRefs, ask, onDeleted]);
}

async function deleteUnusedQuestion(
  scriptRefs: ScriptReference[],
  ask: (question: PendingConfirm | null) => void,
  onDeleted: (ids: Set<string>) => void,
): Promise<PendingConfirm> {
  const close = () => ask(null);
  const settings = await pluginReferences();
  if (settings === undefined) {
    return notice("Could Not Check Plugin Settings", "Plugin settings could not be checked, so nothing was deleted. Try again in a moment.", close);
  }
  const project = useProjectStore.getState().project!;
  const uses = buildUsageMap(project, scriptRefs, settings);
  const unused = project.variables.filter((v) => (uses.get(v.id) ?? []).length === 0);
  if (unused.length === 0) {
    return notice("No Unused Variables", "All variables are referenced by at least one macro, UI element, script or plugin setting.", close);
  }
  return {
    title: "Delete Unused Variables",
    message: <UnusedList unused={unused} />,
    confirmLabel: `Delete ${unused.length}`,
    onConfirm: () => {
      onDeleted(deleteVariables(unused));
      close();
    },
  };
}

function notice(title: string, message: string, close: () => void): PendingConfirm {
  return { title, message, confirmLabel: "OK", onConfirm: close };
}

function UnusedList({ unused }: { unused: VariableConfig[] }) {
  return (
    <>
      <div>{unused.length} variable(s) have no references and will be deleted:</div>
      <ul style={{ margin: "8px 0 0 16px", padding: 0, fontSize: 12 }}>
        {unused.map((v) => <li key={v.id}><code style={codeStyle}>var.{v.id}</code> ({v.label})</li>)}
      </ul>
    </>
  );
}

/** Deletes the variables, and the monitors watching them, as one undo step,
 *  and saves. Monitoring a variable counts as using it, so a monitored one is
 *  never among them; sweeping anyway keeps the rule in one shape at every
 *  delete door. */
function deleteVariables(unused: VariableConfig[]): Set<string> {
  const store = useProjectStore.getState();
  const ids = new Set(unused.map((v) => v.id));
  let keptMonitors = store.project?.monitors ?? [];
  for (const id of ids) keptMonitors = dropMonitorsForVariable(keptMonitors, id);
  store.updateWithUndo(
    {
      variables: (store.project?.variables ?? []).filter((v) => !ids.has(v.id)),
      monitors: keptMonitors,
    },
    `Delete ${unused.length} unused variable(s)`,
  );
  store.debouncedSave();
  return ids;
}
