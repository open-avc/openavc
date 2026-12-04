/**
 * What a control's binding actions name and need, as the IDE checks them.
 *
 * The slots an element's `do` map holds actions in; what a value_map runs, as
 * the binding card reads it; the device, macro or page an action names (a
 * sub-page switch's container and sub-page too) and whether it is there; the
 * fields an action cannot run without; and the device
 * commands the platform is asked about, on controls and in macro steps. The
 * binding card's badges, the Builder's Validate, page delete and the command
 * check all read these, so a new action, or a new spelling of one, is a row
 * here. So is a new place an action can sit (`NESTED_ACTION_FIELDS`, and a
 * matrix row's own route, `rowRoutes`).
 *
 * Where a control holds actions, as the press itself walks them, is
 * `actionSlots` (and `actionsInPlace`, the order a reader lists them in): the
 * server's walk (`action_slots` in core/ui_events.py), over its generated
 * table. The page review reads it.
 *
 * Nothing here knows about geometry, the page review or the canvas: it reads
 * the project's types, the matrix model, the press settings, the page rules'
 * page types and the panel's generated tables only.
 */
import type { MacroStep, ProjectConfig, UIElement } from "../../api/types";
import {
  DESTINATION_ROUTE,
  DISPATCHED_INTERACTIONS,
  NAVIGATION_SENTINELS,
  PRESS_HELD_ACTIONS,
  VALUE_MAP_ENTRIES,
} from "../../api/uiBindingReach.gen";
import { settingsFirst } from "../shared/buttonBindingHelpers";
import { SUBPAGE_CONTAINER, isSubpage } from "../shared/pageType";
import { matrixDestinationPlace, resolveMatrixAxis, type MatrixEntry } from "./matrixModel";

/** The `do.<interaction>` keys that hold action lists. Authored as arrays of
 *  action objects; legacy projects may carry a single object. Matrix sends one
 *  ui.route event the server demuxes into the four route slots — all four are
 *  author-time interactions. */
export const ACTION_SLOTS = [
  "press", "release", "hold", "change", "submit", "select",
  "route", "audio_route", "mute_route", "audio_mute_route",
] as const;

/** The fields inside an action that hold another action: a toggle's off
 *  action and a long press's action, both carried by the first press action.
 *  The panel runs each in its turn, so every reader of a control's actions
 *  looks inside them. The fields of `PRESS_HELD_ACTIONS` (core/ui_events.py),
 *  which `actionSlots` reads from the generated table. */
export const NESTED_ACTION_FIELDS = ["off_action", "hold_action"] as const;

/** The actions this action carries under `NESTED_ACTION_FIELDS`, in that order. */
export function nestedActions(a: Record<string, unknown>): [(typeof NESTED_ACTION_FIELDS)[number], Record<string, unknown>][] {
  return NESTED_ACTION_FIELDS.flatMap((field) => {
    const nested = a[field];
    return nested && typeof nested === "object" && !Array.isArray(nested)
      ? [[field, nested as Record<string, unknown>] as [(typeof NESTED_ACTION_FIELDS)[number], Record<string, unknown>]]
      : [];
  });
}

// --- Where a control holds actions, as the press walks them ------------------

/** One place on a control that holds actions. Mirrors `ActionSlot` in
 *  core/ui_events.py: `kind` is "do" for a `do.<interaction>` list, else the
 *  field the slot is written in; `interaction` runs it; `entries` are what it
 *  holds with their places (a press list's first entry that holds the press's
 *  settings alone is not one); a slot inside an action names that action's
 *  slot and place in `heldBy`, a destination's route its `destination`, a
 *  value_map's entry the value it is for in `key`. */
export interface ActionSlot {
  kind: string;
  interaction: string;
  entries: [number, unknown][];
  heldBy?: [ActionSlot, number];
  destination?: MatrixEntry;
  key?: string;
}

/** Whether the server reads `value` as written: not null, false, 0 or empty
 *  text, and not an empty list or object. */
function written(value: unknown): boolean {
  if (Array.isArray(value)) return value.length > 0;
  if (value && typeof value === "object") return Object.keys(value).length > 0;
  return !!value;
}

function isAction(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

/** A slot holding a list of actions, or one action written alone. */
function listedSlot(kind: string, interaction: string, value: unknown, more: Partial<ActionSlot> = {}): ActionSlot {
  const entries: unknown[] = Array.isArray(value) ? value : [value];
  const places = entries.map((entry, place) => [place, entry] as [number, unknown]);
  return { kind, interaction, entries: settingsFirst(interaction, entries) ? places.slice(1) : places, ...more };
}

/** The press action's held actions a run can reach: each read from the first
 *  press action with the field, when the control has no list of its own for it. */
function heldSlots(doMap: Record<string, unknown>, slots: ActionSlot[]): ActionSlot[] {
  const press = doMap.press;
  const entries: unknown[] = Array.isArray(press) ? press : [press];
  const holder = slots.find((s) => s.kind === "do" && s.interaction === "press");
  if (!holder) return [];
  return Object.entries(PRESS_HELD_ACTIONS).flatMap(([field, interaction]) => {
    const place = entries.findIndex((e) => isAction(e) && Object.prototype.hasOwnProperty.call(e, field));
    // The control's own list for the interaction stands in front of it.
    if (place < 0) return [];
    if (written(doMap[interaction])) return [];
    const held = (entries[place] as Record<string, unknown>)[field];
    return [{ kind: field, interaction, entries: [[0, held]], heldBy: [holder, place] } as ActionSlot];
  });
}

/** Each matrix destination's own route a route can reach: one on the first
 *  row its value routes to. */
function destinationSlots(el: UIElement): ActionSlot[] {
  if (el.type !== "matrix") return [];
  const rows = resolveMatrixAxis((el as unknown as Record<string, unknown>).matrix_config, "destinations");
  return rows.flatMap((row, place) =>
    Array.isArray(row[DESTINATION_ROUTE]) && matrixDestinationPlace(rows, row.value) === place
      ? [listedSlot(DESTINATION_ROUTE, "route", row[DESTINATION_ROUTE], { destination: row })]
      : [],
  );
}

/** The map a value_map action holds its entries in, or null. */
function valueMapEntries(action: unknown): Record<string, unknown> | null {
  if (!isAction(action) || action.action !== "value_map") return null;
  const mapped = action[VALUE_MAP_ENTRIES];
  return isAction(mapped) ? mapped : null;
}

/** The entries of each value_map action `slot` holds, by value as text. */
function mapSlots(slot: ActionSlot): ActionSlot[] {
  return slot.entries.flatMap(([place, action]) => {
    const mapped = valueMapEntries(action);
    if (!mapped) return [];
    return Object.keys(mapped).sort().map((key) => (
      { kind: VALUE_MAP_ENTRIES, interaction: slot.interaction, entries: [[0, mapped[key]]], heldBy: [slot, place], key } as ActionSlot
    ));
  });
}

/**
 * The places `el` holds actions, each with what runs it: the `do` lists in
 * `DISPATCHED_INTERACTIONS` order, then the press action's held actions, then
 * each matrix destination's own route, then every value_map's entries,
 * wherever the value_map sits. Only a place a run can reach is one. Mirrors
 * `action_slots` in core/ui_events.py, which the press itself runs.
 */
export function actionSlots(el: UIElement): ActionSlot[] {
  const bindings = (el as unknown as Record<string, unknown>).bindings;
  const doValue = isAction(bindings) ? bindings.do : undefined;
  const doMap = isAction(doValue) ? doValue : {};
  const slots = DISPATCHED_INTERACTIONS.filter((name) => written(doMap[name])).map((name) => listedSlot("do", name, doMap[name]));
  slots.push(...heldSlots(doMap, slots), ...destinationSlots(el));
  // Grows as it goes: a value_map inside a value_map's entry.
  for (let i = 0; i < slots.length; i++) slots.push(...mapSlots(slots[i]));
  return slots;
}

/**
 * Every action `actionSlots` hands out, with its slot and its place there, in
 * the order a reader lists them: the slots no other holds, and after each
 * action the slots it holds, the same way down. Mirrors `actions_in_place` in
 * core/ui_events.py.
 */
export function actionsInPlace(el: UIElement): [ActionSlot, number, Record<string, unknown>][] {
  const slots = actionSlots(el);
  const held = new Map<ActionSlot, Map<number, ActionSlot[]>>();
  for (const slot of slots) {
    if (!slot.heldBy) continue;
    const [holder, place] = slot.heldBy;
    const byPlace = held.get(holder) ?? new Map<number, ActionSlot[]>();
    byPlace.set(place, [...(byPlace.get(place) ?? []), slot]);
    held.set(holder, byPlace);
  }
  const inPlace = (slot: ActionSlot): [ActionSlot, number, Record<string, unknown>][] => {
    const entries = new Map(slot.entries);
    const inner = held.get(slot) ?? new Map<number, ActionSlot[]>();
    const places = [...new Set([...entries.keys(), ...inner.keys()])].sort((a, b) => a - b);
    return places.flatMap((place) => {
      const entry = entries.get(place);
      return [
        ...(isAction(entry) ? [[slot, place, entry] as [ActionSlot, number, Record<string, unknown>]] : []),
        ...(inner.get(place) ?? []).flatMap(inPlace),
      ];
    });
  };
  return slots.filter((slot) => !slot.heldBy).flatMap(inPlace);
}

/** Each matrix row that carries its own route, with that route's actions. The
 *  panel runs a row's route instead of the element's `do.route` for that row. */
export function rowRoutes(el: UIElement): [MatrixEntry, Record<string, unknown>[]][] {
  if (el.type !== "matrix") return [];
  const config = (el as unknown as Record<string, unknown>).matrix_config;
  return resolveMatrixAxis(config, "destinations").flatMap((row) => {
    const route = row.route;
    if (!Array.isArray(route)) return [];
    const actions = route.filter((a) => a && typeof a === "object" && !Array.isArray(a)) as Record<string, unknown>[];
    return [[row, actions] as [MatrixEntry, Record<string, unknown>[]]];
  });
}

/**
 * Normalize one `do.<interaction>` entry to an array of action objects.
 * Interactions are authored as arrays (multiple actions per touch); legacy
 * projects may still carry a single action object — the panel runtime accepts
 * both. Pass the element's `do` map (`bindings.do`), not the whole bindings.
 */
export function slotActions(
  doMap: Record<string, unknown> | undefined,
  slot: string,
): Record<string, unknown>[] {
  const raw = doMap?.[slot];
  if (!raw || typeof raw !== "object") return [];
  if (Array.isArray(raw)) {
    return raw.filter((a) => a && typeof a === "object") as Record<string, unknown>[];
  }
  const obj = raw as Record<string, unknown>;
  return Object.keys(obj).length > 0 ? [obj] : [];
}

/**
 * The actions a value_map runs, as the binding card's checks read it: each
 * option's action, an option written as a list read item by item, anything
 * that is not an object skipped. Nothing for any other action.
 *
 * Looser than the runtime, which runs one action per option, and than Validate
 * and the page review, which read only that shape. The badges, the "does it
 * reach the device" test and the command list sent to the platform share this
 * reading, so a change to it is made here.
 */
function valueMapActions(a: Record<string, unknown>): Record<string, unknown>[] {
  if (a.action !== "value_map" || !a.map || typeof a.map !== "object") return [];
  return Object.values(a.map as Record<string, unknown>)
    .flatMap((option) => (Array.isArray(option) ? option : [option]))
    .filter((sub): sub is Record<string, unknown> => !!sub && typeof sub === "object");
}

/** True when any action in the list issues a `device.command` — including the
 *  per-option actions inside a `value_map` (how a `select` drives a device:
 *  each chosen option maps to its own command). The engine and the AI validator
 *  treat a value_map's branches the same way, so the editor's "does this control
 *  reach the device?" check must look inside the map too, or a correct
 *  source-selector dropdown looks unwired. One map deep: a map inside an
 *  option is not looked into. */
export function actionsCommandDevice(actions: Record<string, unknown>[]): boolean {
  const isDeviceCommand = (a: Record<string, unknown>) => a.action === "device.command";
  return actions.some((a) => isDeviceCommand(a) || valueMapActions(a).some(isDeviceCommand));
}

/** Reference ids an action can dangle against. */
export interface BindingRefIds {
  deviceIds: ReadonlySet<string>;
  macroIds: ReadonlySet<string>;
  pageIds: ReadonlySet<string>;
  /** The sub-pages among the pages: no page move lands on one, and a
   *  sub-page switch shows nothing else. */
  subpageIds: ReadonlySet<string>;
  /** The Sub-page Containers, on the pages and among the master elements. */
  containerIds: ReadonlySet<string>;
}

/** What a project's actions may name, read off the project as it stands. The
 *  binding card's badges and Validate both check against this. */
export function bindingRefIds(project: ProjectConfig): BindingRefIds {
  const pages = project.ui.pages;
  const controls: UIElement[] = [...pages.flatMap((p) => p.elements ?? []), ...(project.ui.master_elements ?? [])];
  return {
    deviceIds: new Set(project.devices.map((d) => d.id)),
    macroIds: new Set(project.macros.map((m) => m.id)),
    pageIds: new Set(pages.map((p) => p.id)),
    subpageIds: new Set(pages.filter(isSubpage).map((p) => p.id)),
    containerIds: new Set(controls.filter((el) => el.type === SUBPAGE_CONTAINER).map((el) => el.id)),
  };
}

/** What an action names by id. */
type ReferenceKind = "device" | "macro" | "page" | "subpage" | "container";

/** The ids each action names, in the order they are checked: a command's
 *  device, a macro call's macro, a page move's page, a sub-page switch's
 *  container and then its sub-page. A field another action carries means
 *  nothing to the runtime, so it is not read. */
const NAMED_BY_ACTION = new Map<unknown, readonly ReferenceKind[]>([
  ["device.command", ["device"]],
  ["macro", ["macro"]],
  ["ui.navigate", ["page"]],
  ["ui.subpage", ["container", "subpage"]],
]);

/** The field each kind is named in: its own word, except a sub-page, which a
 *  switch names in `page` as a move names its page. */
const FIELD_OF_KIND: Record<ReferenceKind, string> = {
  device: "device",
  macro: "macro",
  page: "page",
  subpage: "page",
  container: "container",
};

/** How the binding card names each kind in its Broken badge. */
export const REFERENCE_NOUNS: Record<ReferenceKind, string> = {
  device: "Device",
  macro: "Macro",
  page: "Page",
  subpage: "Sub-page",
  container: "Sub-page Container",
};

/** Whether a page move can land: a page in the project, or a target the panel
 *  resolves itself (`$back`, `$dismiss`). A page nav's target asks the same. */
export function pageExists(page: unknown, pageIds: ReadonlySet<string>): boolean {
  return pageIds.has(page as string) || NAVIGATION_SENTINELS.has(page as string);
}

/** Which of the project's ids each kind is looked up in. */
const IDS_OF_KIND: Record<ReferenceKind, keyof BindingRefIds> = {
  device: "deviceIds",
  macro: "macroIds",
  page: "pageIds",
  subpage: "subpageIds",
  container: "containerIds",
};

/** Whether what an action names is there to take it. A page move lands on any
 *  page but a sub-page; a switch shows a sub-page and nothing else. */
function resolves(kind: ReferenceKind, id: unknown, ids: BindingRefIds): boolean {
  if (kind === "page") return pageExists(id, ids.pageIds) && !ids.subpageIds.has(id as string);
  return ids[IDS_OF_KIND[kind]].has(id as string);
}

export interface BrokenReference {
  kind: ReferenceKind;
  id: string;
  /** The id is a page the project has, of a type the action cannot take: a
   *  sub-page a move names, or any other page a switch names. */
  wrongPageType?: true;
}

/** A reference that does not resolve, marked when it is a page of the wrong
 *  type rather than one that is not there. */
function broken(kind: ReferenceKind, id: string, ids: BindingRefIds): BrokenReference {
  const namesPage = kind === "page" || kind === "subpage";
  return namesPage && ids.pageIds.has(id) ? { kind, id, wrongPageType: true } : { kind, id };
}

/** The Broken badge's words for a reference. */
function badgeSays({ kind, id, wrongPageType }: BrokenReference): string {
  if (!wrongPageType) return `${REFERENCE_NOUNS[kind]} "${id}" not found`;
  return kind === "page" ? `Page "${id}" is a sub-page` : `Page "${id}" is not a sub-page`;
}

/**
 * The first id an action names that is not in the project, or null when each
 * field is empty or resolves. One action only: a value_map's options are each caller's to
 * walk, because the binding card's badge and Validate read them differently
 * (`valueMapActions`). Each caller words what it finds in its own place.
 * Validate reads a macro step through this too, since a step names its device
 * or macro in the same field an action does.
 */
export function brokenReference(a: Record<string, unknown>, ids: BindingRefIds): BrokenReference | null {
  for (const kind of NAMED_BY_ACTION.get(a.action) ?? []) {
    const id = a[FIELD_OF_KIND[kind]];
    if (id && !resolves(kind, id, ids)) return broken(kind, String(id), ids);
  }
  return null;
}

/** First broken reference in an action — a device/macro/page id that no
 *  longer exists. A value_map runs the per-option action branches, so those
 *  are checked here too — AI tools and imports emit them, and a Broken badge
 *  that misses them lets a dead reference look fine. */
export function actionDanglingRef(
  a: Record<string, unknown>,
  ids: BindingRefIds,
): string | null {
  const found = brokenReference(a, ids);
  if (found) return badgeSays(found);
  for (const sub of valueMapActions(a)) {
    const found = actionDanglingRef(sub, ids);
    if (found) return found;
  }
  return null;
}

/** The fields each action cannot run without. */
const RUNS_ONLY_WITH = new Map<unknown, readonly string[]>([
  ["device.command", ["device", "command"]],
  ["macro", ["macro"]],
  ["state.set", ["key"]],
  ["ui.navigate", ["page"]],
  ["ui.subpage", ["container", "page"]],
  ["script.call", ["function"]],
  ["event.emit", ["event"]],
]);

/** True when an action is missing the field it can't run without — the
 *  runtime silently skips these (e.g. script.call only fires when `function`
 *  is set), so the editor badges them Incomplete instead. Descends into a
 *  value_map's per-option branches like the runtime does. An action named
 *  something else is not judged; one with no name is incomplete. */
export function actionIncompleteCheck(a: Record<string, unknown>): boolean {
  const needs = RUNS_ONLY_WITH.get(a.action);
  if (needs) return needs.some((field) => !a[field]);
  if (a.action === "value_map") {
    const map = a.map as Record<string, unknown> | undefined;
    if (!map || Object.keys(map).length === 0) return true;
    return valueMapActions(a).some(actionIncompleteCheck);
  }
  return !a.action;
}

/**
 * Every `device.command` this element sends, in the objects the project holds.
 *
 * The objects themselves rather than copies: the platform answers about them by
 * identity (`api/commandIssues.ts`), which is what keeps a walker and a
 * validator from inventing two spellings of the same path.
 *
 * An action still missing its device or its command is left out. There is
 * nothing to ask about it yet, and `actionIncompleteCheck` already says so.
 */
export function elementCommandActions(el: UIElement): Record<string, unknown>[] {
  const doMap = ((el.bindings || {}) as Record<string, unknown>).do as
    | Record<string, unknown>
    | undefined;
  const found: Record<string, unknown>[] = [];
  const collect = (a: Record<string, unknown>) => {
    if (a.action === "device.command" && a.device && a.command) found.push(a);
    // The engine runs each mapped entry as an action of its own, so a select's
    // per-option commands are as real as any other; so are a toggle's off
    // action and a long press's action.
    valueMapActions(a).forEach(collect);
    for (const [, nested] of nestedActions(a)) collect(nested);
  };
  for (const slot of ACTION_SLOTS) {
    for (const a of slotActions(doMap, slot)) collect(a);
  }
  for (const [, route] of rowRoutes(el)) route.forEach(collect);
  return found;
}

/**
 * Every command in the project a driver could refuse: pages, master elements
 * and macro steps.
 *
 * The macros are here because Validate reports on them already -- it is where a
 * step aimed at a deleted device turns up -- and a gate that names one kind of
 * broken step while staying quiet about another is the shape this whole check
 * exists to remove. A step's own editor marks it live; this is the sweep
 * somebody runs before handing the room over.
 */
export function projectCommandActions(project: ProjectConfig): Record<string, unknown>[] {
  const found: Record<string, unknown>[] = [];
  for (const page of project.ui?.pages ?? []) {
    for (const el of page.elements ?? []) found.push(...elementCommandActions(el));
  }
  for (const mel of project.ui?.master_elements ?? []) {
    found.push(...elementCommandActions(mel as UIElement));
  }
  for (const macro of project.macros ?? []) {
    (macro.steps ?? []).forEach((step) => {
      found.push(...(stepAndBranches(step).filter(isCommandStep) as unknown as Record<string, unknown>[]));
    });
  }
  return found;
}

/** The macro steps the platform is asked about: a device or group command
 *  with its command chosen. */
function isCommandStep(step: MacroStep): boolean {
  return (step.action === "device.command" || step.action === "group.command") && !!step.command;
}

/**
 * A macro step and every step its branches hold, each before its own branches
 * and `then_steps` before `else_steps`. Validate's step check and the command
 * list for the platform both walk this, so every answer Validate looks up by
 * step is about a step it visits.
 */
export function stepAndBranches(step: MacroStep): MacroStep[] {
  return placedSteps([step]).map(([, each]) => each);
}

/**
 * Each of a macro's steps and every step its branches hold, in
 * `stepAndBranches`' order, with its path in the macro (`steps[0]`,
 * `steps[0].then_steps[1]`): the path the platform places a step at.
 */
export function placedSteps(steps: readonly MacroStep[] | undefined, under = "steps"): [string, MacroStep][] {
  return (steps ?? []).flatMap((step, i): [string, MacroStep][] => {
    const path = `${under}[${i}]`;
    return [
      [path, step],
      ...placedSteps(step.then_steps, `${path}.then_steps`),
      ...placedSteps(step.else_steps, `${path}.else_steps`),
    ];
  });
}
