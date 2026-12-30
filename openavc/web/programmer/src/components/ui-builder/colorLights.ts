/**
 * Connecting a Color Picker to a light, or to anything else that takes a color:
 * which one it is connected to, and what choosing, changing or disconnecting it
 * writes. "Light" below is a row of the Builder's Device list, whatever it is.
 *
 * A connection is ordinary bindings, the same ones the cards under Bindings
 * write by hand: the action that sends the color, the reading it shows and,
 * for a light with a dimmer, the same two for the brightness bar. So there is
 * nothing here to go stale: the light is read back from the bindings.
 *
 * What a light needs that only the author knows, such as a channel number, is
 * asked once (`answer`) and written to every command that takes it.
 *
 * A picker has one light, so choosing one replaces the one it had: the
 * connection's own action, or for a picker connected by hand, the commands
 * that sent its color to a device. Anything else on it, such as a macro or a
 * command that sends something fixed, stays.
 */

import type { ColorLight, LightDimmer, LightReading } from "../../api/colorLights";
import type { UIElement } from "../../api/types";
import { slotActions } from "./bindingActions";
import { COLOR_FIELDS } from "./BindingEditor/eventTokens";

type Action = Record<string, unknown>;
type Slots = Record<string, unknown>;
type Patch = Partial<UIElement>;

/** What a control's action writes for the value it was just moved to. */
const PICKED = "$value";
const TOKENS = new Set<unknown>([PICKED, ...COLOR_FIELDS.map((name) => `$${name}`)]);

const slotsOf = (element: UIElement, half: "show" | "do"): Slots =>
  ((element.bindings as Record<string, Slots> | undefined)?.[half]) ?? {};

/** Whether `action` sends what the light's own does: the same command, to the same light. */
function sameAction(action: Action, own: Action): boolean {
  if (["action", "device", "command"].some((part) => action[part] !== own[part])) return false;
  const params = (action.params ?? {}) as Slots;
  const aimed = Object.entries(own.params as Slots).filter(([, value]) => value !== PICKED);
  return aimed.every(([name, value]) => String(params[name]) === String(value));
}

/** The action that sends the picker's color to `light`, or undefined for none. */
const actionFor = (element: UIElement, light: ColorLight) =>
  slotActions(slotsOf(element, "do"), "change").find((action) => sameAction(action, light.action));

/** The light the picker sends its color to, or undefined for none the list has. */
export function connectedLight(element: UIElement, lights: readonly ColorLight[]): ColorLight | undefined {
  return lights.find((light) => actionFor(element, light));
}

const isAnswered = (value: unknown) => value !== undefined && value !== "";

/** What the author has answered of the light's `needs`, by parameter. */
export function answers(element: UIElement, light: ColorLight): Slots {
  const params = (actionFor(element, light)?.params ?? {}) as Slots;
  return Object.fromEntries(light.needs.map(({ param }) => [param, params[param]]).filter(([, value]) => isAnswered(value)));
}

/** What `light` still needs before a pick reaches it. */
export function stillNeeded(element: UIElement, light: ColorLight): string[] {
  const given = answers(element, light);
  return light.needs.filter(({ param }) => !(param in given)).map(({ label }) => label);
}

/** The light's dimmer, with the answers the color's command was given. */
function answeredDimmer(element: UIElement, light: ColorLight | undefined): LightDimmer | null | undefined {
  if (!light?.dimmer) return light?.dimmer;
  const { action, needs } = light.dimmer;
  const given = Object.fromEntries(Object.entries(answers(element, light)).filter(([param]) => needs.includes(param)));
  return { ...light.dimmer, action: { ...action, params: { ...(action.params as Slots), ...given } } };
}

/** Whether the picker does anything with a color yet. */
export function sendsAColor(element: UIElement): boolean {
  const shown = slotsOf(element, "show").value as { write_back?: boolean } | undefined;
  return slotActions(slotsOf(element, "do"), "change").length > 0 || !!shown?.write_back;
}

/** Whether the brightness bar runs the light's own dimmer (the panel's `runsDimmer`),
 *  rather than darkening the color it sends. */
export function runsDimmer(element: UIElement): boolean {
  return element.show_brightness === true && holdsDimmer(element);
}

/** Whether a dimmer is connected, bar or no bar. */
export function holdsDimmer(element: UIElement): boolean {
  return !!slotsOf(element, "show").brightness || slotActions(slotsOf(element, "do"), "brightness").length > 0;
}

/** Whether the action sends a device what the control was just moved to. */
const sendsPicked = (action: Action) =>
  action.action === "device.command" && Object.values((action.params ?? {}) as Slots).some((value) => TOKENS.has(value));

/** `actions` with the old light's replaced by the new one's, either of which may be none. */
function swapped(actions: Action[], was: Action | undefined, now: Action | undefined): Action[] {
  const added = now ? [now] : [];
  const at = was ? actions.findIndex((action) => sameAction(action, was)) : -1;
  if (at < 0) return [...actions.filter((action) => !sendsPicked(action)), ...added];
  return [...actions.slice(0, at), ...added, ...actions.slice(at + 1)];
}

/** `slots` with one filled, or taken out when there is nothing to put in it. */
function withSlot(slots: Slots, name: string, value: unknown): Slots {
  const { [name]: _was, ...rest } = slots;
  return value === undefined || (Array.isArray(value) && !value.length) ? rest : { ...rest, [name]: value };
}

const shown = (reading: LightReading | null | undefined) => (reading ? { source: "state", key: reading.key } : undefined);

function bound(show: Slots, does: Slots, element: UIElement): Patch {
  const { show: _show, do: _do, ...rest } = (element.bindings ?? {}) as Record<string, unknown>;
  const halves = {
    ...(Object.keys(show).length ? { show } : {}),
    ...(Object.keys(does).length ? { do: does } : {}),
  };
  return { bindings: { ...rest, ...halves } as UIElement["bindings"] };
}

/** What one slot of the picker is connected to: a light, for its color, or a light's dimmer. */
type Connection = Pick<LightDimmer, "action" | "reading"> | null | undefined;

/** Connect one slot, its reading and its action, to `now` in place of `was`. */
function reconnected(
  [show, does]: [Slots, Slots],
  [shows, sends]: [string, string],
  was: Connection,
  now: Connection,
): [Slots, Slots] {
  const actions = swapped(slotActions(does, sends), was?.action, now?.action);
  return [withSlot(show, shows, shown(now?.reading)), withSlot(does, sends, actions)];
}

const COLOR: [string, string] = ["value", "change"];
const BRIGHTNESS: [string, string] = ["brightness", "brightness"];
const COLOR_AND_DIMMER = [COLOR[1], BRIGHTNESS[1]] as const;
const halvesOf = (element: UIElement): [Slots, Slots] => [slotsOf(element, "show"), slotsOf(element, "do")];

const rangeOf = (dimmer: LightDimmer | null | undefined): Patch => ({ min: dimmer?.min, max: dimmer?.max });

/**
 * Connect the picker to `now`, in place of `was`: undefined for a picker that
 * had no light, or to disconnect it. A light with a dimmer turns the
 * brightness bar on, since that is the light's other half.
 */
export function connect(element: UIElement, was: ColorLight | undefined, now: ColorLight | undefined): Patch {
  const dimmer = now?.dimmer;
  const colored = reconnected(halvesOf(element), COLOR, was, now);
  const [show, does] = reconnected(colored, BRIGHTNESS, was?.dimmer, dimmer);
  return { ...bound(show, does, element), ...rangeOf(dimmer), ...(dimmer ? { show_brightness: true } : {}) };
}

/** Turn the brightness bar on, running `light`'s dimmer when it has one, or
 *  off, with whatever dimmer it ran let go. */
export function turnBrightness(on: boolean, element: UIElement, light: ColorLight | undefined): Patch {
  if (on && holdsDimmer(element)) return { show_brightness: true };
  const dimmer = on ? answeredDimmer(element, light) : undefined;
  const [show, does] = halvesOf(element).map((slots) => withSlot(slots, "brightness", undefined));
  const [nextShow, nextDo] = reconnected([show, does], BRIGHTNESS, undefined, dimmer);
  return { ...bound(nextShow, nextDo, element), ...rangeOf(dimmer), show_brightness: on };
}

/** Write one of `light`'s `needs` to the picker's color command, and to its
 *  dimmer's when that takes it too. */
export function answer(element: UIElement, light: ColorLight, param: string, value: string): Patch {
  const [show, does] = halvesOf(element);
  const written = (slot: string, own: Action | undefined) =>
    slotActions(does, slot).map((action) =>
      own && sameAction(action, own) ? { ...action, params: { ...(action.params as Slots), [param]: value } } : action);
  const [change, brightness] = COLOR_AND_DIMMER;
  const dimmer = light.dimmer?.needs.includes(param) ? light.dimmer.action : undefined;
  const next = withSlot(withSlot(does, change, written(change, light.action)), brightness, written(brightness, dimmer));
  return bound(show, next, element);
}
