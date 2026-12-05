/**
 * The question before a macro is deleted, with what still uses it: another
 * macro's step or its trigger on this macro's runs, a control that runs it or
 * shows its progress, a custom control whose own code runs it, a plugin's
 * setting, a script.
 *
 * The answer is the platform's (`api/macroReferences.ts`), asked about the
 * macros and UI as they stand on screen, unsaved. It arrives a moment after
 * the question; until then the dialog says it is checking, and when it cannot
 * be had the dialog says so rather than list nothing. Delete is offered
 * throughout: the list only reports.
 */
import { useEffect, useState } from "react";
import { macroReferences } from "../../api/macroReferences";
import { useProjectStore } from "../../store/projectStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import { ReferencesWarning } from "../shared/ReferencesWarning";

const CHECKING = "checking";
const UNKNOWN = "unknown";

/** What uses the macro: its places, or that the answer has not come, or
 *  that it could not be had. */
type MacroUses = string[] | typeof CHECKING | typeof UNKNOWN;

function useMacroUses(macroId: string): MacroUses {
  const [answer, setAnswer] = useState<{ macroId: string; refs: string[] | undefined } | null>(null);
  useEffect(() => {
    let current = true;
    const project = useProjectStore.getState().project;
    void macroReferences(macroId, { macros: project?.macros ?? [], ui: project?.ui }).then((refs) => {
      if (current) setAnswer({ macroId, refs });
    });
    return () => {
      current = false;
    };
  }, [macroId]);
  if (answer?.macroId !== macroId) return CHECKING;
  return answer.refs ?? UNKNOWN;
}

const NOTE = { marginTop: "var(--space-xs)", fontSize: 12, color: "var(--text-muted)" };

function UsesNote({ uses }: { uses: MacroUses }) {
  if (uses === CHECKING) return <div style={NOTE}>Checking what uses this macro...</div>;
  if (uses === UNKNOWN) return <div style={NOTE}>Could not check what uses this macro.</div>;
  return <ReferencesWarning subject="macro" refs={uses} />;
}

export function MacroDeleteDialog({
  macroId,
  macroName,
  onConfirm,
  onCancel,
}: {
  macroId: string;
  macroName: string;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const uses = useMacroUses(macroId);
  return (
    <ConfirmDialog
      title="Delete Macro"
      message={
        <>
          <div>Delete macro "{macroName}"?</div>
          <UsesNote uses={uses} />
        </>
      }
      confirmLabel="Delete"
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  );
}
