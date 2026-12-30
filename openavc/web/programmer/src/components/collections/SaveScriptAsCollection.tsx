/** The Code view's button that saves the open script as a collection. */
import type { CSSProperties } from "react";
import { Save } from "lucide-react";
import { useProjectStore } from "../../store/projectStore";
import { saveScript } from "./startSaving";

export interface SaveScriptAsCollectionProps {
  /** The file open in the editor, which can also be a driver's or a control's. */
  open: { type: string | null; id: string | null };
  /** The editor holds a change the system does not have, which would be left out. */
  unsaved: boolean;
  style: CSSProperties;
}

export function SaveScriptAsCollection({ open, unsaved, style }: SaveScriptAsCollectionProps) {
  const script = useProjectStore((s) => s.project?.scripts.find((one) => one.id === open.id));
  if (open.type !== "script") return null;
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
