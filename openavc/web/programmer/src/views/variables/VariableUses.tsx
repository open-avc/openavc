/**
 * What still uses a variable, under the question before it is deleted: the
 * project's own parts as they stand on screen, unsaved, the scripts, and the
 * plugin settings that read it, which only the platform can read
 * (`components/shared/pluginSettings.tsx`), all through `buildUsageMap`, as
 * Used By lists them. Delete is offered throughout: the list only reports.
 */
import type { ScriptReference } from "../../api/types";
import { knownSettings, PluginSettingsNote, usePluginSettings } from "../../components/shared/pluginSettings";
import { useProjectStore } from "../../store/projectStore";
import { buildUsageMap } from "./variablesShared";

const SHOWN = 5;

export function VariableUses({ varId, scriptRefs }: { varId: string; scriptRefs: ScriptReference[] }) {
  const project = useProjectStore((s) => s.project);
  const settings = usePluginSettings();
  const usages = project ? buildUsageMap(project, scriptRefs, knownSettings(settings)).get(varId) ?? [] : [];
  return (
    <>
      {usages.length > 0 ? (
        <>
          <div>Variable "{varId}" is used in {usages.length} place(s):</div>
          <ul style={{ margin: "8px 0 0 16px", padding: 0, fontSize: 12 }}>
            {usages.slice(0, SHOWN).map((u, i) => <li key={i}>{u.label}: {u.detail}</li>)}
            {usages.length > SHOWN && <li>...and {usages.length - SHOWN} more</li>}
          </ul>
        </>
      ) : (
        <div>Delete variable "{varId}"?</div>
      )}
      <PluginSettingsNote settings={settings} />
    </>
  );
}
