/**
 * What is dragged onto the page: a control from the palette, or a collection
 * from its tab. Each lands at a size of its own, which the ghost and the
 * footprint on the canvas show.
 */
import type { CollectionSummary, ScreenBox } from "../../api/collectionsClient";
import type { PluginExtension } from "../../api/pluginClient";
import type { UIPage } from "../../api/types";
import { canvasBox } from "../../components/ui-builder/canvasScreen";
import { createDefaultElement, defaultElementSize, layoutOrientation } from "../../components/ui-builder/uiBuilderHelpers";
import type { Size } from "./paletteDrop";

/** What the drag library carries for one, from the card or the palette row. */
export type DragData = { source: string; elementType?: string; collection?: CollectionSummary } | undefined;

export interface Dragged {
  brings: { type: string } | { collection: CollectionSummary };
  /** The ghost's words, and the footprint's on the canvas. */
  ghost: string;
  label: string;
  /** The box it lands at, in percent of the page; null for what takes no
   *  place on it: a whole page, a macro, a script. */
  size: Size | null;
  /** It is kept whole on the page, or in the container it lands in. */
  whole: boolean;
}

interface Place {
  page: UIPage | null;
  layoutId: string | null;
  panelElements: PluginExtension[] | undefined;
}

export function draggedFrom(data: DragData, place: Place): Dragged | null {
  if (data?.source === "palette" && data.elementType) return ofType(data.elementType, place.panelElements);
  if (data?.source === "collection" && data.collection) return ofCollection(data.collection, place);
  return null;
}

function ofType(type: string, panelElements: PluginExtension[] | undefined): Dragged {
  return {
    brings: { type },
    ghost: createDefaultElement(type, new Set()).type,
    label: type,
    size: defaultElementSize(type, panelElements),
    whole: false,
  };
}

function ofCollection(collection: CollectionSummary, { page, layoutId }: Place): Dragged {
  const { spans, name } = collection;
  const span = page && spans[layoutOrientation(page, layoutId)];
  return { brings: { collection }, ghost: name, label: name, size: page && span ? sizeOn(page, span) : null, whole: true };
}

/** The size its controls take on a page. A collection keeps sizes of the whole
 *  screen, and a dialog covers part of it; one too large is made to fit
 *  (openavc/core/collection_place.py does both as it adds). */
function sizeOn(page: UIPage, span: ScreenBox): Size {
  const covers = canvasBox(page, false, { width: 100, height: 100 });
  const w = (span.w / covers.width) * 100;
  const h = (span.h / covers.height) * 100;
  const fit = Math.min(1, 100 / w, 100 / h);
  return { w: w * fit, h: h * fit };
}
