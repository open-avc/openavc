/**
 * What the Builder tells the panel its canvas is drawn in, for the design
 * canvas and for Preview: the project with every edit in it, the page and the
 * screen it is drawn for, and, for the design canvas, the values the devices
 * report (useLiveCanvas.ts). Words, a drag and the other direction are
 * Canvas.tsx's own.
 *
 * The project is the one in memory, sent over postMessage. The design canvas
 * has no other source; Preview takes it over what the server sends it, so
 * unsaved edits stay visible. It is the resolved copy, not the raw one: the
 * canvas IS the panel, and the panel reads a matrix as two finished lists
 * rather than expanding a generator itself.
 *
 * Every message names this origin, which the panel is served from: if the
 * frame were ever on another page, the project stays here. Each post is a
 * statement, never an arrow's value: Safari's engine drops a callback's frame
 * when it ends in a call, and then names the frame the message went to as its
 * sender, which the panel refuses (it takes only its parent's).
 */
import { useCallback, useEffect, useRef, type RefObject } from "react";
import type { ProjectConfig } from "../../api/types";
import { useThemeFilesStore } from "../../store/themeFilesStore";
import { useUiFilesStore } from "../../store/uiFilesStore";
import { projectForPanel } from "./panelProject";
import type { PreviewPlace } from "./previewPlace";
import { useLiveCanvas } from "./useLiveCanvas";

export interface CanvasFrameShows {
  project: ProjectConfig | null;
  /** The page, and the containers switched to show it (previewPlace.ts). */
  shown: PreviewPlace;
  showGrid: boolean;
  /** One hundredth of the shorter side of the screen drawn for, in px. */
  vmin: number;
  /** The design canvas, not Preview. */
  designing: boolean;
}

const always = () => true;

/** Keep the panel in `frame` on what is given. Returns what to do when the frame has loaded. */
export function useCanvasFrame(
  frame: RefObject<HTMLIFrameElement | null>,
  { project, shown, showGrid, vmin, designing }: CanvasFrameShows,
): () => void {
  // What the devices report beats invented numbers, for a custom control too:
  // the panel scopes it per element through that element's grant exactly as it
  // does on glass. Preview has a socket of its own.
  const allValues = useLiveCanvas(frame, designing);
  const uiFilesVersion = useUiFilesStore((s) => s.version);
  const themesVersion = useThemeFilesStore((s) => s.version);

  const now = useRef({ project, shown, view: { showGrid, vmin, uiFilesVersion, themesVersion } });
  useEffect(() => {
    now.current = { project, shown, view: { showGrid, vmin, uiFilesVersion, themesVersion } };
  });

  const sendProject = useCallback((type: string, wanted: () => boolean = always) => {
    const to = frame.current;
    if (!to?.contentWindow || !now.current.project) return;
    void projectForPanel(now.current.project).then((resolved) => {
      if (!wanted()) return;
      const { shown: place, view } = now.current;
      to.contentWindow?.postMessage(
        { type, project: resolved, ...place, ...view, demoState: allValues() },
        window.location.origin,
      );
    });
  }, [frame, allValues]);

  // On every edit, and on every save into ui/ or of a theme: a custom
  // control's markup and a theme are not project data, so that is the only
  // thing that redraws them.
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => sendProject("openavc:editor-project", () => live), 50);
    return () => { live = false; clearTimeout(timer); };
  }, [project, shown, showGrid, uiFilesVersion, themesVersion, sendProject]);

  useEffect(() => {
    frame.current?.contentWindow?.postMessage(
      { type: "openavc:editor-page", ...shown, vmin },
      window.location.origin,
    );
  }, [frame, vmin, shown]);

  // The panel fetches the project for itself too, so a load that misses this
  // message only costs a minor render.
  return useCallback(() => sendProject("openavc:editor-init"), [sendProject]);
}
