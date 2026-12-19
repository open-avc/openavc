import { ConfirmDialog } from "./ConfirmDialog";

interface ChangedElsewhereDialogProps {
  /** The heading; "Changed in Another Session" unless the editor's refusal
   *  can also come from something other than another session. */
  title?: string;
  /** The server's sentence for the refused save ("This driver was changed by
   *  another session since you opened it."). */
  message: string;
  /** What the two saving choices do; the driver editors' words unless the
   *  copy saved now may be no one else's change. */
  explanation?: string;
  /** Throw the unsaved edits away and open the copy that is saved now. */
  onReloadTheirs: () => void;
  /** Save the edits again over the copy that is saved now. */
  onSaveMine: () => void;
  /** Close, keeping the unsaved edits in the editor. */
  onKeepEditing: () => void;
}

const THEIRS_OR_MINE =
  "Reload theirs to see their change, and your unsaved edits are discarded. Save mine over it to " +
  "keep your edits, and their change is replaced.";

/**
 * A save refused because someone else saved the same thing first, and the
 * three ways on from it. Shared by every editor that holds a save to the copy
 * it opened (the Driver Builder, the Code view and the project's own save).
 *
 * "Keep editing" is the cancel: Escape and a click outside answer it, and it
 * has the focus, since it is the one choice that loses nothing.
 */
export function ChangedElsewhereDialog({
  title = "Changed in Another Session",
  message,
  explanation = THEIRS_OR_MINE,
  onReloadTheirs,
  onSaveMine,
  onKeepEditing,
}: ChangedElsewhereDialogProps) {
  return (
    <ConfirmDialog
      title={title}
      message={
        <>
          <p>{message}</p>
          <p style={{ marginTop: "var(--space-md)" }}>{explanation}</p>
        </>
      }
      cancelLabel="Keep Editing"
      extraActionLabel="Reload Theirs"
      onExtraAction={onReloadTheirs}
      confirmLabel="Save Mine Over It"
      destructive
      onConfirm={onSaveMine}
      onCancel={onKeepEditing}
    />
  );
}
