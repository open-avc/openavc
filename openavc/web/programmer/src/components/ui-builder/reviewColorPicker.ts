/**
 * A Color Picker whose dimmer is connected to nothing anybody can move: the
 * bindings of a brightness bar it does not draw.
 *
 * Mirrors openavc/ui/review_color_picker.py, which says why, message for
 * message (tests/test_ui_review_parity.py).
 */

import type { UIElement } from "../../api/types";
import { isPlainObject } from "./authoredValues";
import type { ReviewFinding } from "./reviewFinding";

const KIND = "brightness_bar_off";

/** The halves of the brightness bar's connection that are written. */
function connected(el: UIElement): string[] {
  const halves = (isPlainObject(el.bindings) ? el.bindings : {}) as Record<string, unknown>;
  return ["show", "do"].filter((half) => {
    const slots = halves[half];
    const written = isPlainObject(slots) ? slots.brightness : undefined;
    return Array.isArray(written) || isPlainObject(written) ? Object.keys(written).length > 0 : !!written;
  }).map((half) => `${half}.brightness`);
}

/** A dimmer connected to a brightness bar the picker does not draw. */
export function colorPickerFindings(el: UIElement): ReviewFinding[] {
  if (el.type !== "color_picker" || el.show_brightness === true) return [];
  const written = connected(el).join(" and ");
  if (!written) return [];
  return [{
    elementId: el.id,
    kind: KIND,
    message:
      `${el.id} (color_picker) has ${written}, but its brightness bar is off, so nobody can see ` +
      `or change the light's brightness on it. Set show_brightness to true, or remove ${written}.`,
    key: `${KIND}|${el.id}`,
  }];
}
