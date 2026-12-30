/** The Macros view's buttons that make something else of the open macro: a
 *  script, or a collection to use in any project. */
import type { CSSProperties } from "react";
import { FileCode, Save } from "lucide-react";
import type { MacroConfig } from "../../api/types";
import { saveMacro } from "../collections/startSaving";

interface MacroExportsProps {
  macro: MacroConfig;
  onConvertToScript: () => void;
  style: CSSProperties;
}

export function MacroExports({ macro, onConvertToScript, style }: MacroExportsProps) {
  return (
    <>
      <button onClick={onConvertToScript} style={style}>
        <FileCode size={14} />
        To Script
      </button>
      <button onClick={() => saveMacro(macro)} style={style} title="Save this macro as a collection, to use in any project">
        <Save size={14} />
        Save as Collection
      </button>
    </>
  );
}
