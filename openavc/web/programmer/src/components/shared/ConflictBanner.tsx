/**
 * A project save refused because the project changed on the system since
 * this page loaded it, on every view: first the choice (Reload Theirs, Save
 * Mine Over It, Keep Editing) with the server's own sentence, which is the
 * only one that knows whether another session saved first or the system
 * restarted. Once Keep Editing has closed it, the line across the top says
 * the changes are not saved and offers the same two ways on, while no save
 * goes out on its own (store/projectStore.ts). A failed save's line stays
 * away meanwhile (store/saveState.ts).
 */
import { useProjectStore } from "../../store/projectStore";
import { ChangedElsewhereDialog } from "./ChangedElsewhereDialog";
import { bannerButtonStyle, ProjectBanner } from "./ProjectBanner";

const NO_SENTENCE = "The project on this system changed since this page loaded it.";

/** What the two saving choices do: the copy saved now may be another
 *  session's, or the project as a restart left it. */
const CHOICES = "Reload Theirs opens the project as it is saved now, and your unsaved changes are " +
  "discarded. Save Mine Over It saves your changes over it.";

export function ConflictBanner() {
  const conflictDetected = useProjectStore((s) => s.conflictDetected);
  const choiceOpen = useProjectStore((s) => s.conflictChoiceOpen);
  const message = useProjectStore((s) => s.error) || NO_SENTENCE;
  const forceReload = useProjectStore((s) => s.forceReload);
  const saveMineOverIt = useProjectStore((s) => s.saveMineOverIt);
  const keepEditing = useProjectStore((s) => s.keepEditing);
  if (!conflictDetected) return null;
  if (choiceOpen) {
    return (
      <ChangedElsewhereDialog
        title="Project Not Saved"
        message={message}
        explanation={CHOICES}
        onReloadTheirs={() => { void forceReload(); }}
        onSaveMine={() => { void saveMineOverIt(); }}
        onKeepEditing={keepEditing}
      />
    );
  }
  return (
    <ProjectBanner
      actions={
        <>
          <button onClick={() => { void forceReload(); }} style={bannerButtonStyle.strong}>
            Reload Theirs
          </button>
          <button onClick={() => { void saveMineOverIt(); }} style={bannerButtonStyle.quiet}>
            Save Mine Over It
          </button>
        </>
      }
    >
      <strong>Not saved:</strong> {message}
    </ProjectBanner>
  );
}
