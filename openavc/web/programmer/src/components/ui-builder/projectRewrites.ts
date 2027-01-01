/**
 * When a control is renamed or a page deleted, what the rest of the project
 * says about it follows.
 *
 * A control's id is held by the element itself, its children's `parent`, and
 * each arrangement's placements and hidden list; its `ui.<id>.` state keys by
 * `key`, `state_key` and `source_key` fields in bindings and a step's params,
 * by a macro step's own key and conditions (its branches included), by a
 * trigger's state key and conditions, and by a variable's source key; a
 * `$ui.<id>.` value reference by any other text field in bindings and a step's
 * params, by a step's value, and by a condition's value in a step or a
 * trigger and a trigger's own value, and inside a help request's message
 * sentence (`EMBEDDED_REF`); and its panel events (`ui.<event>.<id>`) by a
 * trigger's event pattern. A Sub-page Container's id is held, besides, by the
 * `container` of each Show Sub-page action and macro step that switches it
 * (`renamedSwitch`), in a control's bindings and a matrix row's own route.
 * Each holder's list is one function here
 * (`renamedElement`, `renamedStep`, `renamedTrigger`, `renamedVariable`,
 * `renamedInLayout`), so a new place a key can sit is one line in its holder's
 * function.
 *
 * Deleting a control reads the same walk: what still names it is each holder
 * a rename of it would rewrite (`controlReferences`). The AI's delete asks
 * find_control_references in openavc/ui/control_references.py, and
 * tests/fixtures/control_reference_cases.json holds the two to one answer.
 *
 * Deleting a page empties a page nav's target on it, drops the moves to it
 * from every place a control or a master keeps actions (each `do` slot, the
 * off and long press actions an action carries, a value_map's options, a
 * matrix row's own route: every place one is written, which is more than the
 * places a press runs, `actionSlots` in bindingActions.ts, so nothing left
 * behind names the page; tests/test_ui_action_slots.py holds it to finding
 * every place the walk holds), takes it out of
 * each master's page list, drops the macro steps that move to it, and drops
 * the trigger conditions that matched on it being the current page
 * (`removePageAndScrubRefs`). A sub-page deleted empties the default of each
 * Sub-page Container that opened on it and takes the Show Sub-page actions
 * and steps that show it; and any page takes the Sub-page Containers it held
 * with it, so a Show Sub-page that switched one of them goes too (`Gone` is
 * the page and those containers together). `removePageFromGroups` takes the
 * page out of each page group, and `settingsWithoutPage` gives the idle page
 * it was to the page that stands in for it, the first regular page left. A
 * control's press mode and what the mode needs ride on the first action of its
 * press list; when the delete takes that action, they are handed to the action
 * that is first now, which sheds any it carried itself, and with no action
 * left they stay as the list's one entry when the press still runs something
 * from them (`pressWithSettings`), so a hold or toggle button stays one and
 * keeps its off or long press action. The AI's page delete is `scrub_page_references` in
 * openavc/cloud/tools/ui_rewrites.py, and leaves the same project.
 *
 * Every array and object nothing in it changed comes back as it was
 * (`mapPreserve`, `filterPreserve`, `withField`): the IDE's undo history
 * snapshots only the sections a change hands back new.
 */
import type {
  Layout,
  MacroConfig,
  MacroStep,
  MasterElement,
  PageGroup,
  Placement,
  ScriptConfig,
  StepCondition,
  TriggerCondition,
  TriggerConfig,
  UIElement,
  UIPage,
  UISettings,
  VariableConfig,
} from "../../api/types";
import { ELEMENT_ID_RULE } from "../../api/projectValues.gen";
import { PRESS_HELD_ACTIONS } from "../../api/uiBindingReach.gen";
import { PRESS_CONFIG_KEYS, pressSettingsAlone, withoutPressConfig } from "../shared/buttonBindingHelpers";
import { SUBPAGE_CONTAINER, isDestination, isRegularPage } from "../shared/pageType";
import { isPlainObject, own } from "./authoredValues";
import { optionAction } from "./bindingActions";
import { isElementId } from "./elementId";
import { takenElementIds } from "./takenElementIds";

/** The same array back when `fn` handed back every item as it was; otherwise
 *  the new one. */
function mapPreserve<T>(arr: T[], fn: (item: T) => T): T[] {
  const next = arr.map(fn);
  return sameItems(next, arr) ? arr : next;
}

function sameItems<T>(after: T[], before: T[]): boolean {
  return after.every((item, i) => item === before[i]);
}

/** The same array back when `keep` kept every item; otherwise the shorter one. */
function filterPreserve<T>(arr: T[], keep: (item: T) => boolean): T[] {
  const kept = arr.filter(keep);
  return kept.length === arr.length ? arr : kept;
}

/** The holder with one field replaced by what `rewrite` makes of it, or the
 *  holder itself when that is the same value. A field that is not set is left
 *  alone. */
function withField<T extends object, K extends keyof T>(
  holder: T,
  field: K,
  rewrite: (value: NonNullable<T[K]>) => T[K],
): T {
  const before = holder[field];
  if (!before) return holder;
  const after = rewrite(before as NonNullable<T[K]>);
  return after === before ? holder : { ...holder, [field]: after };
}

/** A control's id and the one it takes. */
interface IdRename {
  oldId: string;
  newId: string;
}

/** `ui.<oldId>.<rest>` as `ui.<newId>.<rest>`; anything else as it was. */
function renamedStateKey<V>(value: V, { oldId, newId }: IdRename): V {
  if (typeof value !== "string") return value;
  const prefix = `ui.${oldId}.`;
  return (value.startsWith(prefix) ? `ui.${newId}.` + value.slice(prefix.length) : value) as V;
}

/** The fields whose text is a state key, wherever they sit in bindings or a
 *  step's params. */
const STATE_KEY_FIELDS = new Set(["key", "state_key", "source_key"]);

/** A Show Sub-page action or step that switches the renamed control, under
 *  its new id; anything else as it was. A switch names its container by id,
 *  where everything else here names a control by its state keys. */
function renamedSwitch<T extends { action?: unknown; container?: unknown }>(holder: T, { oldId, newId }: IdRename): T {
  return holder.action === "ui.subpage" && holder.container === oldId ? { ...holder, container: newId } : holder;
}

/** Any JSON-shaped value with its state-key fields renamed, and the container
 *  of each Show Sub-page action in it, walked to the bottom: a key field
 *  holding something other than text is walked into. */
function renamedRefsDeep(value: unknown, rename: IdRename): unknown {
  if (Array.isArray(value)) return mapPreserve(value, (v) => renamedRefsDeep(v, rename));
  if (!value || typeof value !== "object") return value;
  const fields = renamedSwitch(value as Record<string, unknown>, rename);
  let changed = fields !== value;
  const next: Record<string, unknown> = {};
  for (const [field, before] of Object.entries(fields)) {
    const after = renamedField(field, before, rename);
    if (after !== before) changed = true;
    next[field] = after;
  }
  return changed ? next : value;
}

function renamedField(field: string, value: unknown, rename: IdRename): unknown {
  if (typeof value !== "string") return renamedRefsDeep(value, rename);
  return STATE_KEY_FIELDS.has(field) ? renamedStateKey(value, rename) : renamedValueRef(value, rename);
}

/** A `$` reference inside a sentence, as the server's resolver reads one in a
 *  help request's message (`_EMBEDDED_REF` in openavc/core/value_resolver.py,
 *  held to this by tests/test_ui_control_references.py). */
const EMBEDDED_REF = /\$([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)/g;

/** A help request with each `$ui.<oldId>.<rest>` its message names inside the
 *  sentence renamed; any other step, or a message naming none, as it was. */
function renamedHelpMessage(step: MacroStep, rename: IdRename): MacroStep {
  if (step.action !== "help.request") return step;
  return withField(step, "message", (message) =>
    typeof message === "string"
      ? message.replace(EMBEDDED_REF, (_whole, key: string) => `$${renamedStateKey(key, rename)}`)
      : message,
  );
}

/** `$ui.<oldId>.<rest>`, a value read from that state key when the action or
 *  step runs, as `$ui.<newId>.<rest>`; anything else as it was. */
function renamedValueRef<V>(value: V, rename: IdRename): V {
  if (typeof value !== "string" || !value.startsWith("$")) return value;
  const renamed = renamedStateKey(value.slice(1), rename);
  return (renamed === value.slice(1) ? value : `$${renamed}`) as V;
}

/** An element under a new id, as a rename reads it: how a copied or
 *  re-mastered element takes its new id. */
export function rewriteElement(el: UIElement, oldId: string, newId: string): UIElement {
  return renamedElement(el, { oldId, newId });
}

/** The element under its new id, wherever it holds the old one: its own id,
 *  its `parent` (a child of a renamed container), and what it says about the
 *  control (`renamedHoldings`). */
function renamedElement(el: UIElement, rename: IdRename): UIElement {
  const { oldId, newId } = rename;
  let next = el.id === oldId ? { ...el, id: newId } : el;
  if (next.parent === oldId) next = { ...next, parent: newId };
  return renamedHoldings(next, rename);
}

/** An element, any control or a master, with what it says about the renamed
 *  one renamed: its bindings' keys, a matrix's rows (each may keep a route of
 *  its own actions), the live names of its own rows and the untyped
 *  `visibility` field. */
function renamedHoldings<E extends UIElement>(el: E, rename: IdRename): E {
  const next = withField(el, "bindings", (b) => renamedRefsDeep(b, rename) as UIElement["bindings"]);
  let record = next as unknown as Record<string, unknown>;
  record = withField(record, "matrix_config", (config) => renamedRefsDeep(config, rename));
  for (const list of ["options", "items"]) {
    record = withField(record, list, (rows) => renamedRowNames(rows, rename));
  }
  return withField(record, "visibility", (v) => renamedRefsDeep(v, rename)) as unknown as E;
}

/** A control's own rows with the key each one's live name is read from renamed. */
function renamedRowNames(rows: unknown, rename: IdRename): unknown {
  if (!Array.isArray(rows)) return rows;
  return mapPreserve(rows, (row) => (isPlainObject(row) ? withField(row, "label_key", (key) => renamedStateKey(key, rename)) : row));
}

/** A condition with its key, and a key its value names, renamed. */
function renamedCondition<C extends { key?: string; value?: unknown }>(c: C, rename: IdRename): C {
  const next = withField(c, "key", (k: string) => renamedStateKey(k, rename));
  return withField(next, "value", (v) => renamedValueRef(v, rename));
}

/** A macro step with its keys renamed: its own key, its value, a help
 *  request's message, its params, its condition and skip guard, and every step
 *  in its branches; and the container a Show Sub-page step switches. */
function renamedStep(step: MacroStep, rename: IdRename): MacroStep {
  const key = (k: string) => renamedStateKey(k, rename);
  const guard = (c: StepCondition) => renamedCondition(c, rename);
  const branch = (steps: MacroStep[]) => mapPreserve(steps, (s) => renamedStep(s, rename));
  let next = withField(renamedSwitch(step, rename), "key", key);
  next = withField(next, "value", (v) => renamedValueRef(v, rename));
  next = renamedHelpMessage(next, rename);
  next = withField(next, "params", (p) => renamedRefsDeep(p, rename) as Record<string, unknown>);
  next = withField(next, "condition", guard);
  next = withField(next, "skip_if", guard);
  next = withField(next, "then_steps", branch);
  return withField(next, "else_steps", branch);
}

/** A trigger with its state key and own value, its conditions' keys and
 *  values, and its event pattern renamed. */
function renamedTrigger(trigger: TriggerConfig, rename: IdRename): TriggerConfig {
  const key = (k: string) => renamedStateKey(k, rename);
  let next = withField(trigger, "state_key", key);
  next = withField(next, "state_value", (v) => renamedValueRef(v, rename));
  next = withField(next, "event_pattern", (p) => renamedEventPattern(p, rename));
  return withField(next, "conditions", (cs) => mapPreserve(cs, (c) => renamedCondition(c, rename)));
}

/** `ui.<event>.<oldId>`, the event the panel sends when that control is
 *  touched, as `ui.<event>.<newId>`; any other pattern as it was. */
function renamedEventPattern(pattern: string, { oldId, newId }: IdRename): string {
  const event = /^ui\.([^.]+)\.([^.]+)$/.exec(pattern);
  return event?.[2] === oldId ? `ui.${event[1]}.${newId}` : pattern;
}

/** A macro with its steps and triggers renamed. A macro that changes carries
 *  a new steps array, even when only a trigger moved. */
function renamedMacro(macro: MacroConfig, rename: IdRename): MacroConfig {
  const steps = macro.steps.map((s) => renamedStep(s, rename));
  const triggers = macro.triggers && mapPreserve(macro.triggers, (t) => renamedTrigger(t, rename));
  if (sameItems(steps, macro.steps) && triggers === macro.triggers) return macro;
  return { ...macro, steps, triggers };
}

function renamedVariable(v: VariableConfig, rename: IdRename): VariableConfig {
  return withField(v, "source_key", (k) => renamedStateKey(k, rename));
}

/** Geometry does not live on the element: every arrangement keys its
 *  placements and hidden list by element id, so a rename has to reach them
 *  or the old id stays behind as an orphan that Validate then reports, once
 *  per renamed control. Same layout back when it never held the id. */
function renamedInLayout(layout: Layout, rename: IdRename): Layout {
  const { oldId, newId } = rename;
  let next = layout;
  if (!!layout.placements && own(layout.placements, oldId) !== undefined) {
    next = { ...next, placements: placementsRenamed(layout.placements, rename) };
  }
  if (layout.hidden?.includes(oldId)) {
    next = { ...next, hidden: layout.hidden.map((id) => (id === oldId ? newId : id)) };
  }
  return next;
}

/** The placements in their order, the renamed one under its new id. */
function placementsRenamed(
  placements: Record<string, Placement>,
  { oldId, newId }: IdRename,
): Record<string, Placement> {
  const next: Record<string, Placement> = {};
  for (const [id, box] of Object.entries(placements)) next[id === oldId ? newId : id] = box;
  return next;
}

function renamedPage(page: UIPage, rename: IdRename): UIPage {
  const elements = mapPreserve(page.elements, (el) => renamedElement(el, rename));
  const layouts = page.layouts && mapPreserve(page.layouts, (l) => renamedInLayout(l, rename));
  if (elements === page.elements && layouts === page.layouts) return page;
  return { ...page, elements, layouts };
}

/** A place a project still names a deleted control from: a control (with its
 *  page; a master has none), a macro whose steps do, one of its triggers, a
 *  variable. */
export type ControlReference =
  | { kind: "binding"; page_id?: string; element_id: string }
  | { kind: "macro"; macro_id: string }
  | { kind: "trigger"; macro_id: string; trigger_id: string }
  | { kind: "variable"; variable_id: string };

/** The parts of a project that can name a control. */
export interface ControlHolders {
  pages: UIPage[];
  master_elements: MasterElement[];
  macros: MacroConfig[];
  variables: VariableConfig[];
}

/**
 * What the project still names the control `id` from, in the project's
 * order: each control on each page, each master, each macro whose steps do and
 * each of its triggers, each variable. A holder names it when a rename of the
 * control would rewrite it, so the places are the rename's own. Nothing while
 * a control or a master with that id is still in the project.
 */
export function controlReferences({ pages, master_elements, macros, variables }: ControlHolders, id: string): ControlReference[] {
  if (takenElementIds(pages, master_elements.map((m) => m.id)).has(id)) return [];
  // Renamed to any other id: only whether a holder would change is read.
  const rename: IdRename = { oldId: id, newId: `${id}_` };
  const names: Names = (holder, renamed) => renamed(holder, rename) !== holder;
  return [
    ...pages.flatMap((page) => page.elements
      .filter((el) => names(el, renamedHoldings))
      .map((el): ControlReference => ({ kind: "binding", page_id: page.id, element_id: el.id }))),
    ...master_elements
      .filter((master) => names(master, renamedHoldings))
      .map((master): ControlReference => ({ kind: "binding", element_id: master.id })),
    ...macros.flatMap((macro) => macroReferences(macro, names)),
    ...variables
      .filter((variable) => names(variable, renamedVariable))
      .map((variable): ControlReference => ({ kind: "variable", variable_id: variable.id })),
  ];
}

/** Whether a rename of the control would rewrite `holder`. */
type Names = <T>(holder: T, renamed: (h: T, r: IdRename) => T) => boolean;

/** The macro, when its steps name the control, then each of its triggers that does. */
function macroReferences(macro: MacroConfig, names: Names): ControlReference[] {
  const steps: ControlReference[] = macro.steps.some((step) => names(step, renamedStep))
    ? [{ kind: "macro", macro_id: macro.id }]
    : [];
  const triggers = (macro.triggers || [])
    .filter((trigger) => names(trigger, renamedTrigger))
    .map((trigger): ControlReference => ({ kind: "trigger", macro_id: macro.id, trigger_id: trigger.id }));
  return [...steps, ...triggers];
}

export interface RenameResult {
  pages: UIPage[];
  master_elements: MasterElement[];
  macros: MacroConfig[];
  variables: VariableConfig[];
  scriptsToReview: string[];  // script file names that mention `ui.<oldId>.`
}

/**
 * Validate a proposed element ID. Returns null if valid, else an error
 * message. Spelled as the platform's rule says (`ELEMENT_ID_RULE`: a
 * lowercase letter, then lowercase letters, digits and underscores), and
 * must not collide with any existing element ID across all pages or
 * master_elements (excluding the element being renamed itself).
 */
export function validateElementId(
  newId: string,
  currentId: string,
  pages: UIPage[],
  masterElements: MasterElement[],
): string | null {
  if (!newId) return "ID cannot be empty.";
  if (newId === currentId) return null;
  if (!isElementId(newId)) return ELEMENT_ID_RULE.sentence;
  const existing = takenElementIds(pages, masterElements.map((m) => m.id));
  existing.delete(currentId);
  if (existing.has(newId)) return `An element with ID "${newId}" already exists.`;
  return null;
}

/**
 * Rename an element across the entire project, rewriting every reference
 * in element bindings, visibility conditions, master elements, macro steps,
 * trigger conditions, and variable source_keys, and the container of every
 * Show Sub-page action and step that switches it. Scripts are NOT
 * auto-rewritten: their source is not read here, so every script with a file
 * is returned in `scriptsToReview` for the caller to warn about.
 */
export function renameElement(
  pages: UIPage[],
  masterElements: MasterElement[],
  macros: MacroConfig[],
  variables: VariableConfig[],
  scripts: ScriptConfig[],
  oldId: string,
  newId: string,
): RenameResult {
  const rename = { oldId, newId };
  return {
    pages: mapPreserve(pages, (p) => renamedPage(p, rename)),
    master_elements: mapPreserve(masterElements, (m) => renamedElement(m, rename) as MasterElement),
    macros: mapPreserve(macros, (m) => renamedMacro(m, rename)),
    variables: mapPreserve(variables, (v) => renamedVariable(v, rename)),
    scriptsToReview: scripts.filter((s) => s.file && s.id).map((s) => s.file),
  };
}

// --- Deleting a page ---

/** What a page delete took: the page, and the Sub-page Containers it held. */
interface Gone {
  pageId: string;
  containers: ReadonlySet<string>;
}

/** The page being deleted and the Sub-page Containers on it, read while it is
 *  still among `pages`: a switch that names a container the project never had
 *  is not this delete's to take. */
function goneWith(pages: UIPage[], pageId: string): Gone {
  const held = pages.filter((p) => p.id === pageId).flatMap((p) => p.elements);
  return { pageId, containers: new Set(held.filter((el) => el.type === SUBPAGE_CONTAINER).map((el) => el.id)) };
}

/** Whether an action or a step is dead once the page is gone: a move to it,
 *  or a sub-page switch that shows it or switches a container it held. */
function isMoveTo(action: unknown, gone: Gone): boolean {
  if (!action || typeof action !== "object") return false;
  const a = action as Record<string, unknown>;
  if (a.action === "ui.navigate") return a.page === gone.pageId;
  if (a.action !== "ui.subpage") return false;
  return a.page === gone.pageId || (typeof a.container === "string" && gone.containers.has(a.container));
}

/** A list of actions without its moves to the deleted page, and what each one
 *  left carries cleaned the same way: the same list when nothing changed.
 *  Whatever is not an action is kept. */
function actionsWithoutMoves(actions: unknown[], gone: Gone): unknown[] {
  const kept = filterPreserve(actions, (a) => !isMoveTo(a, gone));
  return mapPreserve(kept, (a) => actionWithoutMoves(a, gone));
}

/** An action that is not itself a move to the deleted page, with the moves
 *  dropped from what it carries: its off and long press actions (each removed
 *  when it was one) and a value_map's options (an option that was one is
 *  removed). The same action when it carried none. */
function actionWithoutMoves(action: unknown, gone: Gone): unknown {
  if (!isPlainObject(action)) return action;
  let next = action;
  for (const field of Object.keys(PRESS_HELD_ACTIONS)) {
    const carried = own(next, field);
    if (carried === undefined) continue;
    if (isMoveTo(carried, gone)) {
      next = { ...next };
      delete next[field];
    } else {
      next = withField(next, field, (c) => actionWithoutMoves(c, gone));
    }
  }
  if (next.action === "value_map" && isPlainObject(next.map)) {
    next = withField(next, "map", (m) => mapWithoutMoves(m as Record<string, unknown>, gone));
  }
  return next;
}

/** A value_map's options without those whose action moves to the deleted
 *  page. An option holds one action (`optionAction`): one that holds none, a
 *  list of actions included, runs nothing and is left as written. */
function mapWithoutMoves(map: Record<string, unknown>, gone: Gone): Record<string, unknown> {
  let changed = false;
  const next: Record<string, unknown> = {};
  for (const [option, written] of Object.entries(map)) {
    const action = optionAction(written);
    if (isMoveTo(action, gone)) { changed = true; continue; }
    const kept = action ? actionWithoutMoves(action, gone) : written;
    if (kept !== written) changed = true;
    next[option] = kept;
  }
  return changed ? next : map;
}

/** One action slot without its moves to the deleted page: the same value when
 *  it held none, undefined when it held nothing else. A slot holds a list or,
 *  in an older project, one action; a list keeps whatever else it holds. */
function slotWithoutMoves(raw: unknown, gone: Gone): unknown {
  if (!Array.isArray(raw)) return isMoveTo(raw, gone) ? undefined : actionWithoutMoves(raw, gone);
  const kept = actionsWithoutMoves(raw, gone);
  if (kept === raw) return raw;
  return kept.length > 0 ? kept : undefined;
}

/**
 * A press the delete changed, with the press's settings where the panel reads
 * them. They ride on the first action (`PRESS_CONFIG_KEYS`). When the delete
 * took that action, the one that is first now sheds any it carried itself,
 * which were never read, and is handed each one the first carried. With no
 * action left (`kept` is undefined), the settings stay as the list's one entry
 * when the press still runs something from them (`pressSettingsAlone`), so a
 * button whose tap went to the page keeps its long press or off action. An off
 * or long press action that moved to the page goes with it, as one a kept
 * action carries does. `kept` as it is when the first action stayed.
 */
function pressWithSettings(before: unknown, kept: unknown, gone: Gone): unknown {
  const settings = settingsOfDroppedFirst(before, gone);
  if (settings === null) return kept;
  if (kept === undefined) return pressSettingsAlone(settings) ? [settings] : undefined;
  if (!Array.isArray(kept)) return kept;
  const [next, ...rest] = kept;
  if (!isPlainObject(next)) return kept;
  return [{ ...withoutPressConfig(next), ...settings }, ...rest];
}

/** The settings a press's first action carried for the press, without their
 *  own moves to the deleted page, when the delete took that action; null when
 *  it stayed. The first action is the list's first, or the one action an older
 *  project wrote in the list's place. */
function settingsOfDroppedFirst(before: unknown, gone: Gone): Record<string, unknown> | null {
  const first: unknown = Array.isArray(before) ? before[0] : before;
  if (!isPlainObject(first) || !isMoveTo(first, gone)) return null;
  const carried = Object.fromEntries(
    PRESS_CONFIG_KEYS
      .filter((key) => Object.prototype.hasOwnProperty.call(first, key))
      .map((key) => [key, first[key]]),
  );
  return actionWithoutMoves(carried, gone) as Record<string, unknown>;
}

/** One `do` slot without its moves to the deleted page, `undefined` for a
 *  slot left empty; a press keeps its settings. */
function doSlotWithoutMoves(slot: string, before: unknown, gone: Gone): unknown {
  const kept = slotWithoutMoves(before, gone);
  return slot === "press" ? pressWithSettings(before, kept, gone) : kept;
}

/** An element's `do` slots without their moves to the deleted page, every
 *  slot the map holds (the panel runs whichever interaction it is sent), a
 *  slot left empty removed. */
function withoutMovesTo<T extends UIElement | MasterElement>(el: T, gone: Gone): T {
  const bindings = el.bindings as Record<string, unknown> | undefined;
  const doMap = bindings?.do as Record<string, unknown> | undefined;
  if (!doMap || typeof doMap !== "object") return el;
  const nextDo: Record<string, unknown> = { ...doMap };
  let changed = false;
  for (const slot of Object.keys(doMap)) {
    const kept = doSlotWithoutMoves(slot, nextDo[slot], gone);
    if (Object.is(kept, nextDo[slot])) continue;
    changed = true;
    if (kept === undefined) delete nextDo[slot];
    else nextDo[slot] = kept;
  }
  return changed
    ? { ...el, bindings: { ...bindings, do: nextDo } as UIElement["bindings"] }
    : el;
}

/** A matrix's rows without their own route's moves to the deleted page. A row
 *  whose route held nothing else keeps an empty one, which the panel reads as
 *  a row made to do nothing; taking the route away would hand the row to the
 *  matrix's own route instead. Only a list of rows is written; a generated
 *  axis has no route of its own. */
function rowsWithoutMoves<T extends UIElement | MasterElement>(el: T, gone: Gone): T {
  if (el.type !== "matrix") return el;
  const record = el as unknown as Record<string, unknown>;
  return withField(record, "matrix_config", (config) => {
    if (!isPlainObject(config) || !Array.isArray(config.destinations)) return config;
    return withField(config, "destinations", (rows) => mapPreserve(rows as unknown[], (row) => (
      isPlainObject(row) && Array.isArray(row.route)
        ? withField(row, "route", (route) => actionsWithoutMoves(route as unknown[], gone))
        : row
    )));
  }) as unknown as T;
}

/** A control with what pointed at the deleted page cleared: a page nav's
 *  target, the default of a Sub-page Container that opened on it (the
 *  container then opens empty, as one never given a default does), and its
 *  actions. */
function controlWithoutPage<T extends UIElement | MasterElement>(el: T, gone: Gone): T {
  let next = el;
  if (el.type === "page_nav" && el.target_page === gone.pageId) next = { ...next, target_page: "" };
  if (el.type === SUBPAGE_CONTAINER && el.default_page === gone.pageId) next = { ...next, default_page: "" };
  return rowsWithoutMoves(withoutMovesTo(next, gone), gone);
}

/** The pages without the deleted one, each control's links to it cleared.
 *  Every page and element list comes back new. */
export function removePage(pages: UIPage[], pageId: string): UIPage[] {
  const gone = goneWith(pages, pageId);
  return pages
    .filter((p) => p.id !== pageId)
    .map((p) => ({
      ...p,
      elements: p.elements.map((el) => controlWithoutPage(el, gone)),
    }));
}

/** A master without the deleted page in its page list (one left with no page
 *  shows on every page, "*"), and its links to the page cleared as a
 *  control's are. */
function masterWithoutPage(m: MasterElement, gone: Gone): MasterElement {
  let next = m;
  if (Array.isArray(m.pages)) {
    const kept = filterPreserve(m.pages, (pid) => pid !== gone.pageId);
    if (kept !== m.pages) next = { ...m, pages: kept.length > 0 ? kept : "*" };
  }
  return controlWithoutPage(next, gone);
}

/** A trigger's conditions without those that matched on the deleted page
 *  being the current one, whatever their operator. */
function conditionsWithoutPage(conditions: TriggerCondition[], pageId: string): TriggerCondition[] {
  return filterPreserve(conditions, (c) => !(c.key === "system.current_page" && c.value === pageId));
}

/** Macro steps without those that move to the deleted page, or show it or
 *  switch a container it held, their branches included. */
function stepsWithoutPage(steps: MacroStep[], gone: Gone): MacroStep[] {
  const kept = filterPreserve(steps, (step) => !isMoveTo(step, gone));
  const branch = (s: MacroStep[]) => stepsWithoutPage(s, gone);
  return mapPreserve(kept, (step) => withField(withField(step, "then_steps", branch), "else_steps", branch));
}

function macroWithoutPage(macro: MacroConfig, gone: Gone): MacroConfig {
  const next = withField(macro, "steps", (steps) => stepsWithoutPage(steps, gone));
  return withField(next, "triggers", (triggers) => mapPreserve(
    triggers,
    (t) => withField(t, "conditions", (cs) => conditionsWithoutPage(cs, gone.pageId)),
  ));
}

/** The page groups without the deleted page: the same array back when no
 *  group held it. */
export function removePageFromGroups(groups: PageGroup[], pageId: string): PageGroup[] {
  return mapPreserve(groups, (group) => withField(group, "pages", (pages) => filterPreserve(pages, (pid) => pid !== pageId)));
}

/** The page that stands in for one that is missing: the first regular page,
 *  else the first page a move can land on, so never a sub-page (the page
 *  rules' `fallback_page`, openavc/ui/page_rules.py). */
export function fallbackPage(pages: UIPage[]): UIPage | undefined {
  const landable = pages.filter(isDestination);
  return landable.find(isRegularPage) ?? landable[0];
}

/** The panel settings once the page is gone: an idle page that was the deleted
 *  one falls to the page that stands in for it (`fallbackPage`), or to none
 *  when no page is left. The same settings otherwise. */
export function settingsWithoutPage(settings: UISettings, pageId: string, pagesLeft: UIPage[]): UISettings {
  if (settings?.idle_page !== pageId) return settings;
  return { ...settings, idle_page: fallbackPage(pagesLeft)?.id ?? "" };
}

export function removePageAndScrubRefs(
  pages: UIPage[],
  pageId: string,
  masterElements: MasterElement[],
  macros: MacroConfig[],
): {
  pages: UIPage[];
  masterElements: MasterElement[];
  macros: MacroConfig[];
} {
  const gone = goneWith(pages, pageId);
  return {
    pages: removePage(pages, pageId),
    masterElements: mapPreserve(masterElements, (m) => masterWithoutPage(m, gone)),
    macros: mapPreserve(macros, (m) => macroWithoutPage(m, gone)),
  };
}
