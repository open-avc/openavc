/**
 * The line across the top of the app, above every view, when a save was
 * refused because the project changed on the server since this page loaded
 * it: the server's own sentence (the only one that knows whether another
 * session saved over this one or the system restarted), Reload Project (the
 * server's copy, this page's unsaved changes dropped) and Dismiss. A failed
 * save stays away meanwhile (store/saveState.ts).
 */
import { useProjectStore } from "../../store/projectStore";
import { bannerButtonStyle, ProjectBanner } from "./ProjectBanner";

const NO_SENTENCE = "The project was modified by another session. Your changes could not be saved.";

export function ConflictBanner() {
  const conflictDetected = useProjectStore((s) => s.conflictDetected);
  const message = useProjectStore((s) => s.error);
  const forceReload = useProjectStore((s) => s.forceReload);
  const dismissConflict = useProjectStore((s) => s.dismissConflict);
  return conflictDetected && (
    <ProjectBanner
      actions={
        <>
          <button onClick={() => forceReload()} style={bannerButtonStyle.strong}>
            Reload Project
          </button>
          <button onClick={dismissConflict} style={bannerButtonStyle.quiet}>
            Dismiss
          </button>
        </>
      }
    >
      <strong>Conflict:</strong> {message || NO_SENTENCE}
    </ProjectBanner>
  );
}
