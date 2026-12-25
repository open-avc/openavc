/**
 * The Layout panel's warning for a control drawn smaller than the parts inside
 * it that keep their size (a status LED's dot is 20px whatever the box says),
 * stated in the same percentages the panel's fields take.
 */
import type { CSSProperties } from "react";
import type { Placement, UIElement } from "../../../api/types";
import {
  controlMinimumBox,
  controlMinimumPercent,
  type ControlMinimumBox,
  type ElementDefaults,
} from "../controlMinimums";

type Px = { width: number; height: number };

/** Which axes the box is drawn short of the floor on. */
interface Shortfall {
  narrow: boolean;
  short: boolean;
}

function shortfall(boxPx: Px, minimum: ControlMinimumBox): Shortfall {
  return {
    narrow: boxPx.width + 0.5 < minimum.widthPx,
    short: boxPx.height + 0.5 < minimum.heightPx,
  };
}

/** How the sentence says which way it is too small. */
function tooSmallWords({ narrow, short }: Shortfall): string {
  if (narrow && short) return "too small on both axes";
  return narrow ? "too narrow" : "too short";
}

/** A percentage the way it would be typed back into the panel's fields. */
function round2(v: number): number {
  return Math.round(v * 100) / 100;
}

/** The floor as shares of the box it sits in, on each short axis that box has
 *  a size on: a share of a container with no size has no answer. */
function sharesOf(shorts: Shortfall, need: { w: number; h: number }, parentPx: Px): string[] {
  const shares: string[] = [];
  if (shorts.narrow && parentPx.width > 0) shares.push(`width ${round2(need.w)}%`);
  if (shorts.short && parentPx.height > 0) shares.push(`height ${round2(need.h)}%`);
  return shares;
}

/** What to size first when the container has no size on a short axis, or "". */
function unsizedSentence(shorts: Shortfall, parentPx: Px): string {
  const wide = shorts.narrow && parentPx.width <= 0;
  const tall = shorts.short && parentPx.height <= 0;
  if (wide && tall) return " The container is 0px wide and tall, so nothing in it shows until it has a size.";
  if (wide) return " The container is 0px wide, so nothing in it shows until it has a width.";
  return tall ? " The container is 0px tall, so nothing in it shows until it has a height." : "";
}

export function FloorWarning({
  element,
  placement,
  parentPx,
  orientation,
  theme,
  style,
}: {
  element: UIElement;
  placement: Placement;
  /** The box the percentages are of, in reference pixels. */
  parentPx: Px;
  orientation: string;
  theme?: ElementDefaults;
  style: CSSProperties;
}) {
  const boxPx = { width: (placement.w / 100) * parentPx.width, height: (placement.h / 100) * parentPx.height };
  const minimum = controlMinimumBox(element, theme, orientation, boxPx);
  const need = minimum ? controlMinimumPercent(element, parentPx, theme, orientation, boxPx) : null;
  if (!minimum || !need) return null;
  const shorts = shortfall(boxPx, minimum);
  if (!shorts.narrow && !shorts.short) return null;
  const parts = minimum.internals.map((i) => i.part).join(", ");
  const shares = sharesOf(shorts, need, parentPx);
  const where = element.parent ? "the container" : "the page";
  return (
    <div style={style}>
      This {element.type.replace(/_/g, " ")} is {tooSmallWords(shorts)} for what it draws: {parts}{" "}
      {parts.includes(",") ? "keep" : "keeps"} its size however small the box gets. It needs at least{" "}
      {Math.round(minimum.widthPx)}&times;{Math.round(minimum.heightPx)}px
      {shares.length > 0 && `, which here is ${shares.join(" and ")} of ${where}`}
      . Below that it still draws, with its contents cut off.
      {unsizedSentence(shorts, parentPx)}
    </div>
  );
}
