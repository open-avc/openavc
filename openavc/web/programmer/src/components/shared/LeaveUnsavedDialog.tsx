/**
 * The question asked before the IDE leaves a view that holds unsaved work it
 * cannot keep (store/navigationStore.ts): leave and lose it, or stay.
 */
import { useNavigationStore } from "../../store/navigationStore";
import { ConfirmDialog } from "./ConfirmDialog";

export function LeaveUnsavedDialog() {
  const unsaved = useNavigationStore((s) => s.unsaved);
  const waiting = useNavigationStore((s) => s.pendingLeave !== null);
  const confirmLeave = useNavigationStore((s) => s.confirmLeave);
  const cancelLeave = useNavigationStore((s) => s.cancelLeave);

  if (unsaved === null || !waiting) return null;
  return (
    <ConfirmDialog
      title={`Leave ${unsaved}?`}
      message={`${unsaved} has unsaved changes. Leaving discards them.`}
      confirmLabel="Discard & Leave"
      cancelLabel="Stay"
      destructive
      onCancel={cancelLeave}
      onConfirm={confirmLeave}
    />
  );
}
