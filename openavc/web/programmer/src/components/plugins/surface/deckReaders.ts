/**
 * What a Stream Deck does with its settings, for the Stream Deck view to
 * preview a deck as the deck runs it: the numbers in its settings, which
 * entry a key runs on each page and how many pages there are, whether the
 * info screen and the touch strip show the clock, the deck's brightness, idle dim and rule
 * levels, whether a meter draws and over what range, where the strip's zones
 * sit, the serial a virtual deck runs under, the address a network deck is
 * known by, and the action types a key may run.
 *
 * Each function copies one of the Stream Deck plugin's readers, and
 * streamdeckPreview.parity.test.ts holds every one to the plugin's own
 * answers in tests/fixtures/streamdeck_preview_cases.json (a copy of the
 * plugin's case file, which the plugin's tests write and check). The plugin
 * is Python, so a number written as text is read as Python's float() or
 * int() reads it (not Number()), null and booleans become text as Python's
 * str() writes them, and true counts as 1 wherever the plugin reads a number.
 */
import type { TouchZone } from "./types";

type Obj = Record<string, unknown>;

/** The action types a deck runs (key_entries.ACTION_KINDS). */
export const SURFACE_ACTIONS = ["macro", "device.command", "state.set", "navigate"];

/** The strip's width in pixels when the deck cannot say (the Stream Deck +'s). */
export const STRIP_WIDTH = 800;

/** A deck's brightness when neither its unit nor the plugin sets one. */
export const DEFAULT_LEVEL = 70;

/** The port a network deck answers on when its entry names none. */
const NET_DEFAULT_PORT = 5343;

const NAV_DIAL_FIELDS = ["cw", "ccw", "press"];
const ZONE_TOUCHES = ["touch", "long_touch"];
const NESTED_ACTIONS = ["off_action", "hold_action"];
const INFO_CONTENT_FIELDS = ["key", "text", "label", "label_source", "value_source", "icon", "meter"];
const STRIP_SHOWN_FIELDS = [
  "label", "icon", "press", "long_press", "cw", "ccw", "touch", "long_touch", "pressed_cw", "pressed_ccw",
];

// Digits as Python writes them in a number, an underscore allowed between two.
const DIGITS = String.raw`\d(?:_?\d)*`;
const FLOAT_TEXT = new RegExp(
  String.raw`^[+-]?(?:${DIGITS}(?:\.(?:${DIGITS})?)?|\.${DIGITS})(?:[eE][+-]?${DIGITS})?$`
);
const INT_TEXT = new RegExp(String.raw`^[+-]?${DIGITS}$`);

export function isObject(value: unknown): value is Obj {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The entries of a list that are objects; none for a value that is not a list. */
export function objectsOf(value: unknown): Obj[] {
  return Array.isArray(value) ? value.filter(isObject) : [];
}

/** A binding's actions: one action object as a list of one, else the objects in a list. */
export function actionList(value: unknown): Obj[] {
  return isObject(value) ? [value] : objectsOf(value);
}

/** Python's truth of a value: an empty list or object is false. */
function pyTruthy(value: unknown): boolean {
  if (Array.isArray(value)) return value.length > 0;
  if (isObject(value)) return Object.keys(value).length > 0;
  return Boolean(value);
}

/** Python's str() of a value the plugin turns into text: null is "None". */
function pyStr(value: unknown): string {
  if (value === null) return "None";
  if (typeof value === "boolean") return value ? "True" : "False";
  return String(value);
}

/** Python's int(): a number cut toward zero, or whole-number text; else null. */
function intOf(value: unknown): number | null {
  if (typeof value === "boolean") return value ? 1 : 0;
  if (typeof value === "number") {
    const whole = Math.trunc(value);
    return Number.isFinite(whole) ? whole || 0 : null;
  }
  if (typeof value !== "string") return null;
  const text = value.trim();
  return INT_TEXT.test(text) ? Number(text.replace(/_/g, "")) : null;
}

/** A number in a deck's settings (a level, a bound, a delay): a number, or
 *  text Python's float() reads, and finite; null for anything else. */
export function deckNumber(value: unknown): number | null {
  let number: number;
  if (typeof value === "boolean") number = value ? 1 : 0;
  else if (typeof value === "number") number = value;
  else if (typeof value === "string" && FLOAT_TEXT.test(value.trim())) {
    number = Number(value.trim().replace(/_/g, ""));
  } else return null;
  return Number.isFinite(number) ? number : null;
}

/** The key, dial or page an entry's index or page puts it on: a whole
 *  number, 0 or more (true is 1, false 0); null puts it on none. */
export function slotNumber(value: unknown): number | null {
  if (typeof value === "boolean") return value ? 1 : 0;
  return typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;
}

/** The page a navigate, an auto_page rule or a page name names: Python's
 *  int() of it (2.7 is page 2, "3" page 3, "3.0" none). */
export function pageNumber(value: unknown): number | null {
  return intOf(value);
}

/** The key or dial an entry is on. */
export function entryIndex(entry: Obj): number | null {
  return slotNumber(entry.index);
}

/** The page a key's entry is on: 0 when it names none, no page for null. */
export function entryPage(entry: Obj): number | null {
  return entry.page === undefined ? 0 : slotNumber(entry.page);
}

/** True for the entry of `index` on `page`. */
export function isEntryAt(entry: unknown, index: number, page: number): boolean {
  return isObject(entry) && entryIndex(entry) === index && entryPage(entry) === page;
}

/** True for an entry at `index` on any page (a locked key's, a dial's). */
export function isAtIndex(entry: unknown, index: number): boolean {
  return isObject(entry) && entryIndex(entry) === index;
}

/** The key indexes a locked key reserves on every page. */
export function lockedKeyIndexes(view: Obj): Set<number> {
  const indexes = objectsOf(view.global_buttons).map(entryIndex);
  return new Set(indexes.filter((i): i is number => i !== null));
}

/** The entry a key runs on a page: its locked entry, else the key's entry
 *  on that page; the first one wins. */
export function deckAssignment(view: Obj, index: number, page: number): Obj | undefined {
  return (
    objectsOf(view.global_buttons).find((b) => isAtIndex(b, index)) ??
    objectsOf(view.buttons).find((b) => isEntryAt(b, index, page))
  );
}

/** The touch strip zones a deck's settings declare. */
export function declaredZones(view: Obj): Obj[] {
  return isObject(view.touchscreen) ? objectsOf(view.touchscreen.zones) : [];
}

function pressActions(bindings: unknown): Obj[] {
  return isObject(bindings) ? actionList(bindings.press) : [];
}

/** Each action list a navigate is read from: every key's and locked key's
 *  press, a dial's turns and press, and a zone's touches. */
function navigateLists(view: Obj): Obj[][] {
  const keys = [...objectsOf(view.buttons), ...objectsOf(view.global_buttons)];
  const dials = objectsOf(view.dials).flatMap((d) => NAV_DIAL_FIELDS.map((f) => actionList(d[f])));
  const zones = declaredZones(view).flatMap((z) => ZONE_TOUCHES.map((f) => actionList(z[f])));
  return [...keys.map((k) => pressActions(k.bindings)), ...dials, ...zones];
}

/** Call `fn` with the page every navigate action names, as written: in
 *  each action of a list, and in its Off and long press actions. */
export function forEachNavigateTarget(view: Obj, fn: (page: unknown) => void) {
  for (const action of navigateLists(view).flat()) {
    const nested = NESTED_ACTIONS.map((f) => action[f]).filter(isObject);
    for (const each of [action, ...nested]) if (each.action === "navigate") fn(each.page);
  }
}

/** How many pages a deck has: 1 + the highest page its keys, page names,
 *  auto_page rules and navigate actions refer to. */
export function effectivePageCount(view: Obj): number {
  const pages = [
    ...objectsOf(view.buttons).map(entryPage),
    ...objectsOf(view.auto_page).map((rule) => pageNumber(rule.page)),
    ...(isObject(view.page_names) ? Object.keys(view.page_names).map(pageNumber) : []),
  ];
  forEachNavigateTarget(view, (page) => pages.push(pageNumber(page)));
  return 1 + Math.max(0, ...pages.filter((p): p is number => p !== null));
}

/** "clock" or "blank" when the info screen draws nothing (or its source
 *  names one of them), else null: it draws an item, or one element when an
 *  element field is set. */
export function infoIdleMode(info: unknown): "clock" | "blank" | null {
  if (!isObject(info)) return "clock";
  if (info.source === "clock" || info.source === "blank") return info.source;
  if (objectsOf(info.items).length > 0) return null;
  return INFO_CONTENT_FIELDS.some((f) => pyTruthy(info[f])) ? null : "clock";
}

/** True when a dial sets anything a zone under it would show or run. */
export function dialShowsOnStrip(dial: Obj): boolean {
  return (
    STRIP_SHOWN_FIELDS.some((f) => pyTruthy(dial[f])) ||
    liveAdjust(dial.adjust) !== undefined ||
    liveAdjust(dial.pressed_adjust) !== undefined
  );
}

/** "clock" or "blank" when the touch strip has nothing to show (no zone it
 *  declares, no dial worth a zone): its idle word, else the clock. Else null. */
export function stripIdleMode(view: Obj): "clock" | "blank" | null {
  if (declaredZones(view).length > 0 || objectsOf(view.dials).some(dialShowsOnStrip)) return null;
  return isObject(view.touchscreen) && view.touchscreen.idle === "blank" ? "blank" : "clock";
}

/** A level as the deck sets it: a whole number from 0 to 100. */
export function clampLevel(level: number): number {
  return Math.max(0, Math.min(100, Math.trunc(level)));
}

/** A unit's own level (`deck_settings[serial].brightness`) when it reads as a number. */
export function unitLevel(config: Obj, serial: string): number | null {
  const settings = config.deck_settings;
  const entry = isObject(settings) ? settings[serial] : undefined;
  const level = isObject(entry) ? deckNumber(entry.brightness) : null;
  return level === null ? null : clampLevel(level);
}

/** The level a unit with none of its own takes: the plugin-wide `brightness`, else 70. */
export function sharedLevel(config: Obj): number {
  return clampLevel(deckNumber(config.brightness) ?? DEFAULT_LEVEL);
}

/** A deck's level when no auto-brightness rule holds. */
export function baseLevel(config: Obj, serial: string): number {
  return unitLevel(config, serial) ?? sharedLevel(config);
}

/** An idle dim's delay and level, or null when it never dims: either one
 *  does not read as a number, or the delay is not above 0. */
export function idleDimSetting(idleDim: unknown): [number, number] | null {
  if (!isObject(idleDim)) return null;
  const after = deckNumber(idleDim.after_seconds);
  const level = deckNumber(idleDim.level);
  return after !== null && level !== null && after > 0 ? [after, level] : null;
}

/** An auto-brightness rule's level, or null when the deck skips the rule
 *  (no condition, or a level that does not read as a number). */
export function ruleLevel(rule: unknown): number | null {
  if (!isObject(rule) || (rule.when ?? null) === null) return null;
  return deckNumber(rule.level);
}

/** Whether a meter draws: never when off, always when turned on (true or
 *  an object), otherwise when the adjust beside it has both bounds. */
export function meterDraws(meter: unknown, bounds: unknown): boolean {
  if (meter === false) return false;
  if (meter === true || isObject(meter)) return true;
  const adjust = isObject(bounds) ? bounds : {};
  return deckNumber(adjust.min) !== null && deckNumber(adjust.max) !== null;
}

/** A meter's range: its own bounds, else the adjust's, else 0 to 100; a
 *  pair that does not rise reads as 0 to 100. */
export function meterRange(meter: unknown, bounds: unknown): [number, number] {
  const own = isObject(meter) ? meter : {};
  const adjust = isObject(bounds) ? bounds : {};
  const min = deckNumber(own.min) ?? deckNumber(adjust.min) ?? 0;
  const max = deckNumber(own.max) ?? deckNumber(adjust.max) ?? 100;
  return max > min ? [min, max] : [0, 100];
}

/** An adjust that names the state key it writes, as text; else undefined. */
export function liveAdjust(value: unknown): Obj | undefined {
  return isObject(value) && typeof value.key === "string" && value.key ? value : undefined;
}

/** The zone under a dial when the strip declares none: its readout, its
 *  adjust as the swipe (a fader when the dial is one), its press and long
 *  press as the touches unless it sets its own. */
export function dialZone(dial: Obj): TouchZone {
  const live = liveAdjust(dial.adjust);
  return {
    label: dial.label,
    icon: dial.icon,
    unit: dial.unit,
    display_decimals: dial.display_decimals,
    meter: dial.meter,
    value_source: isObject(dial.adjust) ? dial.adjust.key : undefined,
    touch: dial.touch ?? dial.press,
    long_touch: dial.long_touch ?? dial.long_press,
    drag_adjust: live && (pyTruthy(dial.fader) ? { ...live, fader: true } : { ...live }),
  } as TouchZone;
}

/** The zones the strip shows under `dialCount` dials when it declares none. */
export function defaultZonesFromDials(dials: unknown, dialCount: number): TouchZone[] {
  const entries = objectsOf(dials);
  return Array.from({ length: dialCount }, (_, i) =>
    dialZone(entries.find((d) => entryIndex(d) === i) ?? {})
  );
}

/** A zone's x or width as written, cut to a whole pixel; else `fallback`. */
function placement(value: unknown, fallback: number): number {
  if (typeof value === "boolean") return value ? 1 : 0;
  return typeof value === "number" ? Math.trunc(value) || 0 : fallback;
}

/** Each strip zone's x and width across `width` pixels: the declared zones,
 *  else one under each dial, each without its own taking an even share. */
export function layOutZones(view: Obj, dialCount: number, width: number): { x: number; w: number }[] {
  const declared = declaredZones(view);
  const zones: Obj[] = declared.length ? declared : (defaultZonesFromDials(view.dials, dialCount) as Obj[]);
  if (!zones.length) return [];
  const slot = Math.floor(width / zones.length);
  return zones.map((z, i) => ({ x: placement(z.x, i * slot), w: placement(z.w, slot) }));
}

/** The serial a virtual deck's entry runs under: its serial as text, cut to
 *  letters, digits, - and _ ("Lobby Deck.1" is "LobbyDeck1"). */
export function virtualEntrySerial(entry: unknown): string {
  if (!isObject(entry)) return "";
  return (entry.serial === undefined ? "" : pyStr(entry.serial)).replace(/[^A-Za-z0-9_-]/g, "");
}

/** The address a network deck's entry is known by ("host:port"), or null
 *  for one the plugin does not connect to: no host, or no port from 1 to 65535. */
export function networkDeckKey(entry: unknown): string | null {
  if (!isObject(entry)) return null;
  const host = (entry.host === undefined ? "" : pyStr(entry.host)).trim();
  const port = entry.port === undefined ? NET_DEFAULT_PORT : intOf(entry.port);
  return host && port !== null && port > 0 && port < 65536 ? `${host}:${port}` : null;
}
