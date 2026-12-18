/** What a Programmer tab says when the server it reconnects to runs another
 *  version than the one it loaded (useWebSocket.ts hands it what
 *  /api/startup-status answered at the first connect and at each reconnect).
 *
 *  A tab left open across an update, a rollback or a cloud update keeps
 *  running the screens it loaded with. The first version the tab hears is
 *  its own; a ready server on another one gets a notice that stays up, with a
 *  Reload button, once per version. The tab never reloads by itself, so
 *  unsaved edits are not lost. A server back on the tab's own version takes
 *  the notice down, and one too old to name its version says nothing. */
import { useToastStore } from "../store/toastStore";
import type { StartupStatus } from "../api/startupStatus";

export interface VersionChangeNotice {
  /** What a connection's ask of the server's start ended on (null: no
   *  answer, or the connection it was for is gone). */
  heard: (status: StartupStatus | null) => void;
}

export function versionChangeNotice(
  reload: () => void = () => window.location.reload(),
): VersionChangeNotice {
  let loaded: string | null = null;
  let shown: { id: string; version: string } | null = null;
  const takeDown = () => {
    if (shown) useToastStore.getState().removeToast(shown.id);
    shown = null;
  };
  return {
    heard(status) {
      const version = status?.phase === "ready" ? status.version : "";
      if (!version) return;
      if (loaded === null) {
        loaded = version;
        return;
      }
      if (version === loaded) {
        takeDown();
        return;
      }
      if (shown?.version === version) return;
      takeDown();
      const id = useToastStore.getState().addToast(versionMessage(version), "info", 0, {
        label: "Reload",
        run: reload,
      });
      shown = { id, version };
    },
  };
}

/** The notice's words. */
export function versionMessage(version: string): string {
  return `OpenAVC is now version ${version}. Reload this page to use it.`;
}
