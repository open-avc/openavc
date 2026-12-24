/**
 * An icon name the panel draws nothing for.
 *
 * The panel draws a control's icon by its name from its sprite (icons.svg),
 * draws an old Lucide name as the sprite id it has now, and draws an uploaded
 * picture (`assets://`) as it is (web/panel/modules/words.js). A name in
 * neither list draws nothing, while this Builder may still preview it: Lucide's
 * React icons answer to more names than the sprite has. Both lists are written
 * by scripts/build-icons.mjs (spriteIconNames.ts).
 *
 * What is read is what `drawIcon` draws: the style's icon over the control's
 * own, and each state's icon in a `show.look`, in either of the look's forms
 * (reviewLooks.ts), where the type draws each. A value that is not text names
 * no icon.
 *
 * The warning names the closest icon the panel has (closestIcon.ts) when one is
 * close enough to be what was meant.
 *
 * Mirrors openavc/ui/review_icons.py and `icon_findings` in page_review.py.
 */

import type { UIElement } from "../../api/types";
import { HONORED_PROPERTIES, STATE_ICON_TYPES } from "../../api/uiBindingReach.gen";
import { isPlainObject, own } from "./authoredValues";
import { PANEL_ICON_NAMES, closestIcon } from "./closestIcon";
import { showOf, type ReviewFinding } from "./reviewFinding";
import { lookCarried } from "./reviewLooks";

const UPLOADED_ICON = "assets://";

const REMEDY = "Use one the icon picker offers (the panel's icons are Lucide's).";

/** Whether the panel draws nothing for an icon written as `icon`: text that
 *  names neither a sprite icon nor an old name for one, nor an uploaded picture. */
export function drawsNothing(icon: unknown): icon is string {
  return (
    typeof icon === "string" &&
    icon !== "" &&
    !icon.startsWith(UPLOADED_ICON) &&
    !PANEL_ICON_NAMES.has(icon)
  );
}

/** The icon `drawIcon` draws for the control itself: the style's, else its own. */
function drawnIcon(el: UIElement): unknown {
  const style: unknown = el.style;
  const styleIcon = isPlainObject(style) ? style.icon : undefined;
  return styleIcon || el.icon;
}

function stateSays(state: string, icon: string): string {
  const closest = closestIcon(icon);
  return closest ? `${state} ('${icon}'; the closest is '${closest}')` : `${state} ('${icon}')`;
}

/** The control's own icon, where this type draws it. */
function ownIconFindings(el: UIElement): ReviewFinding[] {
  const icon = (own(HONORED_PROPERTIES, el.type) ?? []).includes("icon") ? drawnIcon(el) : null;
  if (!drawsNothing(icon)) return [];
  const closest = closestIcon(icon);
  const hint = closest ? ` (the closest is '${closest}')` : "";
  return [{
    elementId: el.id,
    kind: "unknown_icon",
    message: `${el.id} (${el.type}): the panel has no icon named '${icon}'${hint}, so it draws none. ${REMEDY}`,
    key: `unknown_icon|${el.id}|icon`,
  }];
}

/** A look's per-state icons, where this type draws them. */
function stateIconFindings(el: UIElement): ReviewFinding[] {
  const look = STATE_ICON_TYPES.includes(el.type) ? showOf(el)?.look : null;
  const unknown = (isPlainObject(look) ? lookCarried(look, "icon") : [])
    .flatMap(([name, icon]) => (drawsNothing(icon) ? [stateSays(name, icon)] : []));
  if (!unknown.length) return [];
  return [{
    elementId: el.id,
    kind: "unknown_icon",
    message:
      `${el.id} (${el.type}): show.look names an icon the panel does not have for ` +
      `${unknown.join(", ")}, and draws none there. ${REMEDY}`,
    key: `unknown_icon|${el.id}|look.icon`,
  }];
}

/** An icon name the panel draws nothing for, where this type draws it: its own
 *  icon, and a look's per-state icons. */
export function iconFindings(el: UIElement): ReviewFinding[] {
  return [...ownIconFindings(el), ...stateIconFindings(el)];
}
