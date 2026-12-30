/** The Code view's button that saves the open script as a collection. */
import type { CSSProperties } from "react";
import { Save } from "lucide-react";
import { useProjectStore } from "../../store/projectStore";
import { saveScript } from "./startSaving";

export interface SaveScriptAsCollectionProps {
  id: string;
  /** The editor holds a change the system does not have, which would be left out. */
  unsaved: boolean;
  style: CSSProperties;
}

export function SaveScriptAsCollection({ id, unsaved, style }: SaveScriptAsCollectionProps) {
  const script = useProjectStore((s) => s.project?.scripts.find((one) => one.id === id));
  return (
    <button
      onClick={() => script && saveScript(script)}
      disabled={!script || unsaved}
      title={unsaved ? "Save the script first" : "Save this script as a collection, to use in any project"}
      style={{ ...style, opacity: script && !unsaved ? 1 : 0.5 }}
    >
      <Save size={14} />
      Save as Collection
    </button>
  );
}
