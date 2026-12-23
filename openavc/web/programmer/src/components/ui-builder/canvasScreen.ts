/**
 * The screen the UI Builder draws on: the preset chosen in the toolbar, as the
 * Builder store holds it (`useChosenScreen`), which both previews draw at as it
 * is; the canvas's screen, that preset turned for a portrait arrangement
 * (`canvasScreen`; `presetForOrientation` says why); and the part of it a page
 * is drawn at (`canvasBox`). The canvas column sizes the canvas by it and the
 * toolbar's preset list says it in its tooltip, so the two cannot disagree
 * about the size on screen.
 */
import type { UIPage } from "../../api/types";
import { PAGE_RULES } from "../../api/projectValues.gen";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { opensOver, pageTypeOf } from "../shared/pageType";
import { layoutOrientation, presetForOrientation } from "./pageGeometry";
import { SCREEN_PRESETS } from "./uiBuilderHelpers";

export interface ScreenSize {
  width: number;
  height: number;
}

/** The screen preset chosen in the toolbar, if the store's index names one. */
export function useChosenScreen(): ScreenSize | undefined {
  return SCREEN_PRESETS[useUIBuilderStore((s) => s.screenPresetIndex)];
}

export function canvasScreen(chosen: ScreenSize | undefined, page: UIPage | null, layoutId: string | null): ScreenSize {
  return presetForOrientation(chosen, layoutOrientation(page ?? undefined, layoutId));
}

/**
 * The size the canvas draws `page` at on `screen`: the whole screen, or in the
 * design canvas the box a dialog or a sidebar opens in, which is a percentage
 * of the screen (a sidebar is always its full height).
 *
 * EDIT mode only. Authoring a dialog means seeing its contents at true size,
 * so the canvas becomes the dialog. PREVIEW means behaving like the runtime,
 * where a dialog floats over a full screen with a backdrop behind it -- so
 * preview keeps the whole screen and lets the panel draw the overlay itself.
 * Shrinking it here was half of why a working Cancel button looked broken:
 * the preview never rendered an overlay at all, it rendered the dialog's page
 * flat inside a dialog-sized box.
 */
export function canvasBox(page: UIPage, previewMode: boolean, screen: ScreenSize): ScreenSize {
  if (previewMode || !opensOver(page)) return screen;
  const defaults = PAGE_RULES.overlay_box;
  if (pageTypeOf(page) === "sidebar") {
    return { width: percentOf(screen.width, page.overlay?.width ?? defaults.sidebar.width), height: screen.height };
  }
  return {
    width: percentOf(screen.width, page.overlay?.width ?? defaults.overlay.width),
    height: percentOf(screen.height, page.overlay?.height ?? defaults.overlay.height),
  };
}

function percentOf(size: number, percent: number): number {
  return Math.round((percent / 100) * size);
}
