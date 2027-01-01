/**
 * The real panel in a frame, showing what it is handed: the same
 * `/panel/?edit=1` document the canvas embeds, seeded and then re-seeded over
 * postMessage, so a change shows up in a frame without a save and without a
 * round trip to the server.
 *
 * `edit=1` is what keeps it honest as a preview rather than a live panel: the
 * panel opens no WebSocket in edit mode, so state is whatever `demoState`
 * carries and a control here cannot command a real room.
 *
 * With `showAs` it is a panel being tried out instead (`tryout=1`,
 * web/panel/modules/tryout.js): touched, it answers as a panel in a space
 * does, in the case named, and it is connected to nothing either.
 *
 * The preview iframe is served from this same origin; each message targets it
 * explicitly rather than "*" so credential-bearing project config isn't
 * broadcast. The panel reads a matrix as two finished lists and has no
 * expander, so what goes over is the resolved copy. The post is a statement,
 * never the arrow's value, for the reason Canvas gives.
 */
import { useEffect, useRef } from "react";
import { getTunnelPrefix, type ThemeDefinition } from "../../api/restClient";
import { resolveProjectMatrices } from "../../api/matrixPreview";
import type { ProjectConfig } from "../../api/types";
import type { ShowAs } from "./automatic/behaviors";

export interface PanelFrameShows {
  /** The project as it stands in the editor, unsaved edits and all. */
  project: ProjectConfig;
  pageId: string | null;
  /** A working-copy theme applied without saving it. Null uses the project's own. */
  inlineTheme?: ThemeDefinition | null;
  /** State the panel should pretend it has, so controls draw with values in them. */
  demoState?: Record<string, unknown>;
  /** A case to show on a panel that can be touched; left out, a still preview. */
  showAs?: ShowAs;
  /** The images to draw with, as data addresses by name, in place of the project's. */
  images?: Record<string, string>;
  /** Themes the project's pages name that are not among those saved here, by id. */
  themes?: Record<string, ThemeDefinition>;
}

/** What the iframe that shows it is given. `vmin` is the type scale to draw
 *  at, in px; left out, the frame's own size decides it. */
export function usePanelFrame(shows: PanelFrameShows, vmin?: number) {
  const ref = useRef<HTMLIFrameElement>(null);
  const latest = useRef(shows);
  useEffect(() => { latest.current = shows; });

  const { project, pageId, inlineTheme = null, demoState, showAs, images, themes } = shows;
  const mode = showAs === undefined ? "edit=1" : "preview=1&tryout=1";

  const post = (type: string, what: PanelFrameShows, live: () => boolean) => {
    void resolveProjectMatrices(what.project).then((resolved) => {
      if (!live()) return;
      ref.current?.contentWindow?.postMessage(
        { type, showGrid: false, ...what, inlineTheme: what.inlineTheme ?? null, project: resolved },
        window.location.origin,
      );
    });
  };

  const onLoad = () => {
    if (pageId) post("openavc:editor-init", latest.current, () => true);
  };

  useEffect(() => {
    if (!pageId) return;
    let live = true;
    const timer = setTimeout(() => {
      post("openavc:editor-project", { project, pageId, inlineTheme, demoState, showAs, images, themes }, () => live);
    }, 40);
    return () => { live = false; clearTimeout(timer); };
  }, [project, pageId, demoState, inlineTheme, showAs, images, themes]);

  return {
    ref,
    onLoad,
    key: `${pageId}:${mode}`,
    src: `${getTunnelPrefix()}/panel/?page=${encodeURIComponent(pageId ?? "")}&${mode}${vmin ? `&vmin=${vmin}` : ""}`,
  };
}
